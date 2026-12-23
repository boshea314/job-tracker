"""Form filling around the database: what to fill, the cover letter, saving each run, and
the user's "I submitted this". Screens call these; the browser work is in page.py.
"""

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp import config
from jobapp.boards import board
from jobapp.constants import NOT_APPLIED_STATUSES
from jobapp.letters import service as letters
from jobapp.letters.claude import ClaudeUnavailable, choose_backend
from jobapp.letters.draft import Draft
from jobapp.letters.pdf import build_pdf
from jobapp.letters.posting import PostingError, fetch_posting
from jobapp.letters.store import letter_for_application, new_letter
from jobapp.letters.writer import write_angle, write_letter
from jobapp.links import clean_link, job_key
from jobapp.models import Application, CoverLetter, FormRun, Letter, QueueItem, Setting
from jobapp.profile import full_name
from jobapp.tracker import add_application, find_duplicates, update_application
from jobapp.userdata import get_facts, get_profile

from .answers import Job
from .page import FillResult, LetterFill
from .sites import Refused, form_target

SUBMITTED = "Submitted - Pending Response"
LETTERS_SETTING = "forms_cover_letters"
LETTER_MODES = [("Write a draft when the job has no approved letter", "draft"),
                ("Only use letters I've approved", "approved")]
TO_DO = {"To do", "Needs you", "Filled - review tab", None, ""}


def letter_mode(session: Session) -> str:
    row = session.get(Setting, LETTERS_SETTING)
    return row.value if row and row.value in {v for _, v in LETTER_MODES} else "draft"


def set_letter_mode(session: Session, mode: str) -> None:
    if mode not in {v for _, v in LETTER_MODES}:
        raise ValueError(f"Unknown mode {mode!r}")
    row = session.get(Setting, LETTERS_SETTING) or Setting(key=LETTERS_SETTING)
    row.value = mode
    session.add(row)


# ---------- what to fill ----------

@dataclass
class Target:
    job: Job
    application_id: int | None = None
    queue_item_id: int | None = None
    letter_id: int | None = None
    profile: dict = field(default_factory=dict)
    resume: Path | None = None


def resume_file(profile: dict) -> Path | None:
    system = "windows" if sys.platform.startswith("win") else "linux"
    raw = ((profile.get("resume_path") or {}).get(system) or "").strip()
    return Path(raw) if raw else None


def target_for(session: Session, application_id: int | None = None,
               queue_item_id: int | None = None) -> Target:
    if application_id is not None:
        app = session.get(Application, application_id)
        if app is None:
            raise ValueError("That job is no longer in the tracker.")
        job = Job(app.company, app.role, app.link, salary_low=app.low_salary,
                  salary_high=app.high_salary)
        letter = session.scalar(select(Letter.id).where(Letter.application_id == app.id)
                                .order_by(Letter.id.desc()))
    elif queue_item_id is not None:
        item = session.get(QueueItem, queue_item_id)
        if item is None:
            raise ValueError("That job is no longer in the queue.")
        job = Job(item.company or "", item.role, item.link)
        letter = None
    else:
        raise ValueError("Choose a job to fill.")
    profile = get_profile(session)
    return Target(job, application_id, queue_item_id, letter, profile, resume_file(profile))


# ---------- the cover letter ----------

def _approved(session: Session, letter_id: int | None) -> CoverLetter | None:
    if letter_id is None:
        return None
    return session.scalar(select(CoverLetter).where(CoverLetter.letter_id == letter_id,
                                                    CoverLetter.approved.is_(True)))


def _letter_text(draft: Draft, name: str) -> str:
    return "\n\n".join([draft.salutation, *draft.paragraphs, f"Best,\n{name}"])


class LetterSource:
    """Hands a cover letter to the form, once per fill, writing a draft only if allowed.

    An approved letter is used as it is. Otherwise, in "draft" mode, Claude writes one with
    the usual checks; a draft that fails a check is not used and the field is flagged.
    """

    def __init__(self, engine: Engine, target: Target,
                 backend_for: Callable[[Session], object] = choose_backend):
        self.engine, self.target, self.backend_for = engine, target, backend_for
        self.result: LetterFill | None = None
        self.done = False

    def __call__(self, kind: str) -> LetterFill | None:
        if not self.done:
            self.done = True
            try:
                self.result = self._get()
            except (ClaudeUnavailable, ValueError, OSError) as e:
                self.result = LetterFill(note=f"no letter: {e}")
        return self.result

    def _get(self) -> LetterFill | None:
        t = self.target
        name = full_name(t.profile)
        with Session(self.engine) as s:
            approved = _approved(s, t.letter_id)
            if approved is not None:
                letter = s.get(Letter, t.letter_id)
                draft = Draft(approved.salutation or "", Draft.split(approved.body))
                pdf = Path(letter.pdf_path) if letter.pdf_path else None
                return LetterFill(text=_letter_text(draft, name),
                                  pdf=pdf if pdf and pdf.is_file() else None,
                                  source=f"approved letter v{approved.version}",
                                  note="" if pdf and pdf.is_file() else "the approved PDF is missing")
            if letter_mode(s) != "draft":
                return LetterFill(note="no approved letter: write one on the Letters page")
            backend = self.backend_for(s)
        if not name:
            return LetterFill(note="add your name in Settings > Profile first")
        with Session(self.engine) as s, s.begin():
            if t.application_id is not None:
                letter = letter_for_application(s, s.get(Application, t.application_id))
            else:
                letter = new_letter(s, t.job.company or "Company", t.job.role,
                                    posting_url=t.job.link)
            letter.posting_text = letter.posting_text or t.job.posting_text
            t.letter_id = letter.id
            facts = get_facts(s)
        angle = write_angle(backend, t.job.posting_text, facts, company=t.job.company,
                            role=t.job.role)
        if angle.fails:
            return LetterFill(note="the draft's angle failed its checks; open it on the "
                                   "Letters page")
        with Session(self.engine) as s, s.begin():
            letters.save_angle_result(s, t.letter_id, angle)
        with Session(self.engine) as s:
            job = letters.letter_job(s, t.letter_id)
        written = write_letter(backend, job.angle, job.details, job.facts, job.used)
        with Session(self.engine) as s, s.begin():
            letters.save_letter_result(s, t.letter_id, written, job.positioning_id,
                                       "written while filling a form")
        if written.report.fails:
            return LetterFill(note="the draft failed its checks; fix it on the Letters page")
        pdf = build_pdf(t.job.company or "Company", written.draft.salutation,
                        written.draft.paragraphs, config.letters_folder() / "Drafts", name=name)
        return LetterFill(text=_letter_text(written.draft, name), pdf=pdf,
                          source="draft letter (not yet approved)", draft=True)


def posting_text(link: str | None) -> str:
    try:
        return fetch_posting(link or "").text
    except PostingError:
        return ""


# ---------- saving runs ----------

def save_run(session: Session, target: Target, result: FillResult) -> FormRun:
    run = FormRun(queue_item_id=target.queue_item_id, application_id=target.application_id,
                  letter_id=target.letter_id, site=result.site, url=result.url,
                  outcome=result.outcome, fields_json=json.dumps(result.to_json()))
    session.add(run)
    if target.queue_item_id is not None:
        item = session.get(QueueItem, target.queue_item_id)
        item.status = "Needs you" if result.outcome == "Needs you" else "Filled - review tab"
        item.date_filled = date.today()
    session.flush()
    return run


def refused_run(session: Session, target: Target, message: str) -> FormRun:
    result = FillResult(site=board(target.job.link), url=target.job.link or "",
                        outcome="Not filled", reasons=[message])
    run = save_run(session, target, result)
    if target.queue_item_id is not None:
        session.get(QueueItem, target.queue_item_id).status = "Needs you"
    return run


def latest_run(session: Session, application_id: int | None = None,
               queue_item_id: int | None = None) -> FormRun | None:
    q = select(FormRun).order_by(FormRun.id.desc())
    q = q.where(FormRun.application_id == application_id) if application_id is not None \
        else q.where(FormRun.queue_item_id == queue_item_id)
    return session.scalar(q)


def run_result(run: FormRun) -> dict:
    return json.loads(run.fields_json or "{}")


# ---------- "I submitted this" (rule 3: only from the user's button) ----------

def mark_submitted(session: Session, run_id: int) -> Application:
    run = session.get(FormRun, run_id)
    if run is None:
        raise ValueError("That fill is gone.")
    today = date.today()
    if run.application_id is not None:
        app = session.get(Application, run.application_id)
        changes = {}
        if app.status in NOT_APPLIED_STATUSES:
            changes["status"] = SUBMITTED
        if app.date_submitted is None:
            changes["date_submitted"] = today
        if changes:
            update_application(session, app.id, changes)
    else:
        item = session.get(QueueItem, run.queue_item_id)
        dupes = find_duplicates(session, item.link, item.company, item.role)
        if dupes:
            app = dupes[0].app
            if app.status in NOT_APPLIED_STATUSES:
                update_application(session, app.id, {"status": SUBMITTED,
                                                     "date_submitted": today})
        else:
            app = add_application(session, company=item.company or "Unknown company",
                                  role=item.role, link=item.link, status=SUBMITTED,
                                  date_submitted=today)
        item.status = "Logged in tracker"
        run.application_id = app.id
    if run.letter_id is not None:
        letter = session.get(Letter, run.letter_id)
        if letter.application_id is None:
            letter.application_id = app.id
    run.submitted_at = datetime.now()
    return app


# ---------- the queue ----------

def add_to_queue(session: Session, link: str, company: str, role: str | None) -> QueueItem:
    link, company = (link or "").strip(), (company or "").strip()
    if not link or not company:
        raise ValueError("A link and a company are needed.")
    item = QueueItem(link=link, company=company, role=(role or "").strip() or None,
                     status="To do", clean_link=clean_link(link), job_key=job_key(link))
    session.add(item)
    session.flush()
    return item


def skip(session: Session, queue_item_id: int) -> None:
    session.get(QueueItem, queue_item_id).status = "Skipped"


@dataclass
class Row:
    kind: str          # "queue" or "tracker"
    id: int
    company: str
    role: str
    site: str
    status: str
    last_fill: str


def rows(session: Session, show_all: bool = False) -> list[Row]:
    """Queue items still to do (or all), then tracker jobs filled but not yet submitted."""
    out: list[Row] = []
    for item in session.scalars(select(QueueItem).order_by(QueueItem.id.desc())):
        if not show_all and item.status not in TO_DO:
            continue
        run = latest_run(session, queue_item_id=item.id)
        out.append(Row("queue", item.id, item.company or "", item.role or "", board(item.link),
                       item.status or "To do", run.outcome if run else ""))
    seen: set[int] = set()
    for run in session.scalars(select(FormRun).where(FormRun.application_id.is_not(None),
                                                     FormRun.queue_item_id.is_(None))
                               .order_by(FormRun.id.desc())):
        if run.application_id in seen:
            continue
        seen.add(run.application_id)
        if run.submitted_at and not show_all:
            continue
        app = session.get(Application, run.application_id)
        out.append(Row("tracker", app.id, app.company, app.role or "", board(app.link),
                       app.status, run.outcome))
    return out


# ---------- one whole fill ----------

def fill(engine: Engine, application_id: int | None = None, queue_item_id: int | None = None,
         *, opener=None, backend_for: Callable[[Session], object] = choose_backend) -> int:
    """Open the job's form in the app's Chrome, fill it, save the run. Returns the run id.

    Runs off the screen's thread. The Chrome tab is left open for the user.
    """
    from .chrome import open_tab
    from .page import fill_page
    opener = opener or open_tab
    with Session(engine) as s:
        target = target_for(s, application_id, queue_item_id)
    try:
        where = form_target(target.job.link)
    except Refused as e:
        with Session(engine) as s, s.begin():
            return refused_run(s, target, str(e)).id
    target.job.posting_text = posting_text(target.job.link)
    with opener(where.url) as page:
        if not target.job.posting_text:   # other sites: the page itself is the posting
            target.job.posting_text = page.inner_text("body")[:20000]
        result = fill_page(page, where.site, target.profile, target.job, target.resume,
                           LetterSource(engine, target, backend_for))
    with Session(engine) as s, s.begin():
        return save_run(s, target, result).id

