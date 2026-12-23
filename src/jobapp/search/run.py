"""One search run: read every watched board, keep jobs that fit, queue the new ones."""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp.letters.posting import PostingError, _get_json
from jobapp.links import clean_link, job_key
from jobapp.models import QueueItem
from jobapp.quality import match_key
from jobapp.tracker import find_duplicates

from .boards import Board, Found, board_of, known_companies, read_board, watchlist
from .filter import blocked, first_fit, in_us, why_not
from .searches import Search, add_boards, get_searches, save_last_run

TYPE = "Found by saved search"
WORKERS = 6


@dataclass
class Report:
    boards: int = 0
    seen: int = 0                 # jobs read from boards
    fit: int = 0                  # jobs that fit a search
    added: list[int] = field(default_factory=list)       # new queue item ids, to pre-fill
    duplicates: int = 0           # same company and role, queued as Skipped
    known: int = 0                # already in the tracker or queue
    board_errors: list[str] = field(default_factory=list)
    needs_you: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)     # pasted links that didn't fit, why
    from_feed: int = 0            # Greenhouse, Lever and Ashby jobs in the hiring.cafe feed

    def summary(self) -> str:
        parts = [f"{len(self.added)} new job{'s' * (len(self.added) != 1)} queued",
                 f"{self.known} already known"]
        if self.duplicates:
            parts.append(f"{self.duplicates} possible duplicate{'s' * (self.duplicates != 1)}")
        if self.boards:
            parts.append(f"{self.boards} boards read")
        if self.board_errors:
            parts.append(f"{len(self.board_errors)} couldn't be read")
        return ", ".join(parts) + "."


MONEY = re.compile(r"\$\s?\d[\d,.]*\s?[kK]?(?:\s*(?:-|–|to)\s*\$?\s?\d[\d,.]*\s?[kK]?)?"
                   r"(?:\s*(?:/|per)\s*(?:hour|hr|year|yr))?")


def _pay(text: str) -> str:
    """Just the dollar range: some boards give a paragraph."""
    if len(text) <= 80 and "$" in text:
        return text.strip()
    m = MONEY.search(text or "")
    return m.group(0).strip() if m else ""


def _notes(f: Found, source: str) -> str:
    pay = f"{_pay(f.pay)} (posting)" if _pay(f.pay) else "no salary listed"
    where = f.location or ("Remote" if f.remote else "location not listed")
    posted = f" Posted {f.posted.date():%m/%d/%Y}." if f.posted else ""
    return f"{pay}; {where}; source: {source}.{posted}"


def queue_found(session: Session, f: Found, source: str, report: Report) -> None:
    """Add one fitting job unless it is already known. Mirrors the overnight task."""
    key = f.job_key
    if key and (session.scalar(select(QueueItem.id).where(QueueItem.job_key == key).limit(1))
                or any(d.reason == "same job link"
                       for d in find_duplicates(session, f.link, None, None))):
        report.known += 1
        return
    item = QueueItem(link=f.link, type=TYPE, company=f.company, role=f.title,
                     clean_link=clean_link(f.link), job_key=key, notes=_notes(f, source),
                     date_filled=None, status="To do")
    wanted = match_key(f.company, f.title)
    same = [d.app for d in find_duplicates(session, None, f.company, f.title)]
    queued = [q for q in session.scalars(select(QueueItem).where(QueueItem.company == f.company))
              if match_key(q.company, q.role) == wanted]
    if same or queued:
        item.status = "Skipped"
        item.notes = "Skipped: possible duplicate of a job already in the " + \
            ("tracker" if same else "queue") + ". " + item.notes
        report.duplicates += 1
        session.add(item)
        return
    session.add(item)
    session.flush()
    report.added.append(item.id)


def _read_all(boards: list[Board], names: dict[Board, str], get_json, report: Report
              ) -> list[Found]:
    def one(b: Board):
        try:
            return read_board(b, names.get(b, ""), get_json), None
        except PostingError as e:
            gone = "no longer exists" in str(e)
            return [], f"{b.key}: " + ("board not found (the company may have moved)" if gone
                                       else str(e).split(". Paste")[0])
    found: list[Found] = []
    with ThreadPoolExecutor(WORKERS) as pool:
        for jobs, error in pool.map(one, boards):
            found += jobs
            if error:
                report.board_errors.append(error)
    return found


def run_search(engine: Engine, *, get_json: Callable[..., object] = _get_json,
               now: datetime | None = None,
               hiringcafe: Callable[[], tuple[list[str], str | None]] | None = None) -> Report:
    """The whole search. hiringcafe, when given, returns (job links, needs-you reason)."""
    now = now or datetime.now(timezone.utc)
    report = Report()
    with Session(engine) as s:
        searches = get_searches(s)
        boards = watchlist(s)
        names = known_companies(s)
    if not searches:
        raise ValueError("Add a search in Settings > Searches first.")
    feed_keys: set[str] = set()
    if hiringcafe:
        links, reason = hiringcafe()
        if reason:
            report.needs_you.append(f"hiring.cafe: {reason}")
        ats = [l for l in links if board_of(l)]
        feed_keys = {k for l in ats if (k := job_key(l))}
        report.from_feed = len(feed_keys)
        new = {b for l in ats if (b := board_of(l))} - set(boards)
        with Session(engine) as s, s.begin():
            add_boards(s, [b.key for b in new])
        boards = sorted(set(boards) | new, key=lambda b: b.key)
    report.boards = len(boards)
    found = _read_all(boards, names, get_json, report)
    report.seen = len(found)
    with Session(engine) as s, s.begin():
        for f in found:
            search = first_fit(searches, f, now)
            if search:
                report.fit += 1
                queue_found(s, f, search.name, report)
            elif f.job_key in feed_keys and in_us(f) and not blocked(f):
                # the user's hiring.cafe feed already chose it, with its own filters
                report.fit += 1
                queue_found(s, f, "hiring.cafe", report)
        save_last_run(s, {"day": date.today().isoformat(), "summary": report.summary(),
                          "board_errors": report.board_errors, "needs_you": report.needs_you})
    return report


LINK = re.compile(r"https?://[^\s\"'<>()\[\]]+")


def links_in(text: str) -> list[str]:
    """Job links in pasted text, such as a Google results page, in order, without repeats."""
    out: dict[str, None] = {}
    for raw in LINK.findall(text or ""):
        raw = raw.rstrip(".,;:")
        if "google." in raw and "url?" in raw:      # Google's redirect links: take the target
            from urllib.parse import parse_qs, urlsplit
            q = parse_qs(urlsplit(raw).query)
            raw = (q.get("q") or q.get("url") or [raw])[0]
        if board_of(raw):
            out[clean_link(raw) or raw] = None
    return list(out)


def run_links(engine: Engine, text: str, *, get_json: Callable[..., object] = _get_json,
              now: datetime | None = None, source: str = "pasted links") -> Report:
    """Pasted links through the same filter and duplicate check. Their boards are watched."""
    now = now or datetime.now(timezone.utc)
    report = Report()
    links = links_in(text)
    if not links:
        raise ValueError("No Greenhouse, Lever or Ashby job links found in what you pasted.")
    with Session(engine) as s:
        searches = get_searches(s)
        names = known_companies(s)
    if not searches:
        raise ValueError("Add a search in Settings > Searches first.")
    wanted = {job_key(l): l for l in links}
    boards = sorted({board_of(l) for l in links}, key=lambda b: b.key)
    report.boards = len(boards)
    found = [f for f in _read_all(boards, names, get_json, report) if f.job_key in wanted]
    report.seen = len(found)
    missing = set(wanted) - {f.job_key for f in found}
    report.skipped += [f"{wanted[k]}: no longer listed" for k in missing]
    with Session(engine) as s, s.begin():
        add_boards(s, [b.key for b in boards])
        for f in found:
            search = first_fit(searches, f, now)
            if search is None:
                reasons = {why_not(x, f, now) for x in searches}
                report.skipped.append(f"{f.company}, {f.title}: doesn't fit ({', '.join(sorted(reasons))})")
                continue
            report.fit += 1
            queue_found(s, f, source, report)
    return report


__all__ = ["Report", "run_search", "run_links", "links_in", "queue_found", "Search"]
