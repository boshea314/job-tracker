"""What the letter screens do, kept out of Qt so it can be tested.

Claude calls run on a worker thread. The main thread gathers their inputs here, the worker
runs the writer, and the main thread saves the result here.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from jobapp import config
from jobapp.models import Application, CoverLetter, Letter, Positioning
from jobapp.profile import full_name
from jobapp.userdata import get_facts, get_profile, save_facts

from .angle import Angle
from .check import Report
from .draft import Draft
from .facts import Fact
from .pdf import build_pdf
from .store import (approve, latest_angle, letter_for_application, load_draft, save_angle,
                    save_version, used_sentences, versions)
from .writer import AngleResult, LetterResult, check_draft


def open_for_application(session: Session, app_id: int) -> int:
    app = session.get(Application, app_id)
    if app is None:
        raise ValueError("That job is no longer in the tracker.")
    return letter_for_application(session, app).id


def set_posting(session: Session, letter_id: int, text: str, url: str | None = None) -> None:
    letter = session.get(Letter, letter_id)
    letter.posting_text = text.strip() or None
    if url is not None:
        letter.posting_url = url.strip() or None


@dataclass
class AngleJob:
    posting: str
    facts: dict[str, Fact]
    company: str
    role: str | None


def angle_job(session: Session, letter_id: int) -> AngleJob:
    letter = session.get(Letter, letter_id)
    return AngleJob(letter.posting_text or "", get_facts(session), letter.company, letter.role)


def save_angle_result(session: Session, letter_id: int, result: AngleResult) -> None:
    details = dict(result.details)
    details["fails"], details["warns"] = result.fails, result.warns
    save_angle(session, session.get(Letter, letter_id), result.angle, details)


def save_edited_angle(session: Session, letter_id: int, angle: Angle) -> None:
    """The user changed the angle by hand: keep its details, save it as the latest."""
    found = latest_angle(session, session.get(Letter, letter_id))
    details = dict(found[2]) if found else {}
    details.pop("row_fact_ids", None)
    save_angle(session, session.get(Letter, letter_id), angle, details)


@dataclass
class LetterJob:
    angle: Angle
    details: dict[str, Any]
    facts: dict[str, Fact]
    used: list[str]
    positioning_id: int


def letter_job(session: Session, letter_id: int) -> LetterJob:
    letter = session.get(Letter, letter_id)
    found = latest_angle(session, letter)
    if found is None:
        raise ValueError("Write the angle first.")
    row, angle, details = found
    return LetterJob(angle, details, get_facts(session),
                     used_sentences(session, exclude_letter_id=letter_id), row.id)


def save_letter_result(session: Session, letter_id: int, result: LetterResult,
                       positioning_id: int | None, note: str | None = None) -> CoverLetter:
    letter = session.get(Letter, letter_id)
    positioning = session.get(Positioning, positioning_id) if positioning_id else None
    return save_version(session, letter, result.draft, positioning=positioning, note=note)


def recheck(session: Session, letter_id: int, draft: Draft) -> Report:
    """Checks for the letter as it stands in the editor, run as the user types."""
    found = latest_angle(session, session.get(Letter, letter_id))
    details = found[2] if found else {}
    return check_draft(draft, get_facts(session), details.get("branch", "other"),
                       used_sentences(session, exclude_letter_id=letter_id),
                       details.get("key_terms", []))


def latest_version(session: Session, letter_id: int) -> CoverLetter | None:
    rows = versions(session, session.get(Letter, letter_id))
    return rows[-1] if rows else None


def save_manual_edit(session: Session, letter_id: int, draft: Draft) -> CoverLetter:
    """The user edited the text: keep the edit as a new version, with the last one's notes."""
    last = latest_version(session, letter_id)
    if last is not None:
        prev = load_draft(last)
        draft.fact_ids = draft.fact_ids or prev.fact_ids
        draft.confirm = draft.confirm or prev.confirm
        draft.questions = draft.questions or prev.questions
    return save_version(session, session.get(Letter, letter_id), draft,
                        positioning=None, note="edited by hand")


def approve_version(session: Session, version_id: int, folder: Path | None = None) -> Path:
    """Make the PDF in the letters folder and mark this version approved."""
    version = session.get(CoverLetter, version_id)
    letter = session.get(Letter, version.letter_id)
    try:
        name = full_name(get_profile(session))
    except ValueError:
        raise ValueError("Add your first and last name in Settings > Profile first.") from None
    draft = load_draft(version)
    out = build_pdf(letter.company, draft.salutation, draft.paragraphs,
                    folder or config.letters_folder(), name=name)
    approve(session, version, str(out))
    return out


def fact_id_for(text: str, taken: set[str]) -> str:
    base = "_".join(re.findall(r"[a-z0-9]+", text.lower())[:4]) or "answer"
    fid, n = base[:60], 2
    while fid in taken:
        fid, n = f"{base[:56]}_{n}", n + 1
    return fid


def add_answer_as_fact(session: Session, text: str, where: str) -> Fact:
    """Save an answer the user gave as an approved fact, in exactly the words they saw."""
    text, where = text.strip(), where.strip()
    if not text or not where:
        raise ValueError("A fact needs its wording and where it happened.")
    facts = get_facts(session)
    numbers = tuple(dict.fromkeys(m.rstrip(".,") for m in
                                  re.findall(r"\d[\d,.]*\+?%?", text)))
    fact = Fact(id=fact_id_for(text, set(facts)), kind="support", status="ok", where=where,
                text=text, numbers=numbers)
    save_facts(session, [*facts.values(), fact])
    return fact


def known_places(session: Session) -> list[str]:
    """The "where" values already in the user's facts, for the answer box."""
    return sorted({f.where for f in get_facts(session).values() if f.where})
