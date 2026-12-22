"""Load CSV exports of the sheet. Safe to re-run until the final import.

After `--final`, the database is the only record and imports are refused, so an old
export can never overwrite edits made in the app.
"""

import argparse
import csv
import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .constants import QUEUE_STATUSES, TRACKER_HEADER
from .links import clean_link, job_key
from .db import get_engine
from .models import Application, QueueItem, Setting, StatusHistory, now
from .quality import match_key, problems, salary_period


@dataclass
class Result:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    missing: int = 0
    kept: int = 0  # edited in the app, so the sheet's values were not applied
    warnings: list[str] = field(default_factory=list)


def parse_money(raw: str) -> Decimal | None:
    m = re.fullmatch(r"\$?\s*([\d,]+(?:\.\d+)?)\s*(?:/\s*(?:hr|hour|yr|year))?", raw.strip(), re.I)
    return Decimal(m[1].replace(",", "")) if m else None


def parse_date(raw: str) -> date | None:
    try:
        return datetime.strptime(raw.strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _norm(text: str | None) -> str:
    return re.sub(r"\W+", " ", (text or "").lower()).strip()


def _read(path: Path, width: int) -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [[c.strip() for c in (r + [""] * width)[:width]] for r in csv.reader(f)]


def _key(seen: Counter, *parts: str | None) -> str:
    """Content-based key, so sorting the sheet doesn't scramble history. Repeats get a number."""
    base = "|".join(p or "" for p in parts)
    seen[base] += 1
    return hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()


def _refuse_after_final(session: Session) -> None:
    if done := session.get(Setting, "sheet_retired_at"):
        raise SystemExit(f"The sheet was retired on {done.value}. The database is the record "
                         "now, so nothing was imported.")


def retire_sheet(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        _refuse_after_final(session)
        session.add(Setting(key="sheet_retired_at", value=now().date().isoformat()))


_BOOKKEEPING = {"import_key", "sheet_row", "missing_from_sheet"}


def _added_in_app(session: Session) -> dict[tuple, list[Application]]:
    """Rows the user added in the app, by job key and company + role, waiting to be matched."""
    found: dict[tuple, list[Application]] = {}
    for row in session.scalars(select(Application).where(Application.import_key.is_(None))):
        found.setdefault((row.job_key, match_key(row.company, row.role)), []).append(row)
    return found


def _keep_app_edits(row: Application, values: dict, result: Result) -> None:
    differs = sorted(k for k, v in values.items()
                     if k not in _BOOKKEEPING and getattr(row, k) != v)
    row.import_key, row.sheet_row, row.missing_from_sheet = (
        values["import_key"], values["sheet_row"], False)
    result.kept += 1
    if differs:
        result.warnings.append(f"row {values['sheet_row']} ({row.company}): edited in the app, "
                               f"kept the app's values; the sheet differs on {', '.join(differs)}")


def _save(session: Session, model, records: list[dict], result: Result) -> None:
    _refuse_after_final(session)
    existing = {r.import_key: r for r in session.scalars(
        select(model).where(model.import_key.is_not(None)))}
    # An empty export is a mistake, not a cleared tracker.
    if existing and not records:
        raise SystemExit("The CSV has no rows but the database does. Nothing was changed.")
    added_in_app = _added_in_app(session) if model is Application else {}
    for values in records:
        row = existing.pop(values["import_key"], None)
        if row is None and added_in_app:
            match = added_in_app.get((values["job_key"],
                                      match_key(values["company"], values["role"])))
            if match:
                _keep_app_edits(match.pop(0), values, result)
                continue
        if row is not None and getattr(row, "edited_in_app", False):
            _keep_app_edits(row, values, result)
            continue
        if row is None:
            row = model(**values)
            session.add(row)
            result.added += 1
            if model is Application:
                session.flush()
                session.add(StatusHistory(application_id=row.id, new_status=row.status))
            continue
        changed = {k: v for k, v in values.items() if getattr(row, k) != v}
        if model is Application and "status" in changed:
            session.add(StatusHistory(application_id=row.id, old_status=row.status,
                                      new_status=changed["status"]))
        for k, v in {**changed, "missing_from_sheet": False}.items():
            if getattr(row, k) != v:
                setattr(row, k, v)
        if changed.keys() - {"sheet_row"}:
            result.updated += 1
        else:
            result.unchanged += 1
    for row in existing.values():
        if getattr(row, "edited_in_app", False):
            continue  # the user is working on this row in the app; keep it on screen
        row.missing_from_sheet = True
        result.missing += 1


def import_tracker(engine: Engine, path: Path) -> Result:
    rows = _read(path, 9)
    if not rows or rows[0] != TRACKER_HEADER:
        raise SystemExit(f"{path}: columns don't match the Tracking Template tab.")
    result, records, seen = Result(), [], Counter()
    for n, r in enumerate(rows[1:], start=2):
        company, status, role, low_s, high_s, date_s, link, reason, notes = r
        if not company:
            if any((role, low_s, high_s, date_s, link)):
                result.warnings.append(f"row {n}: has data but no company; skipped")
            continue  # the sheet has prefilled blank rows
        warn = lambda msg: result.warnings.append(f"row {n} ({company}): {msg}")
        low, high, submitted = parse_money(low_s), parse_money(high_s), parse_date(date_s)
        for label, raw, value in (("low salary", low_s, low), ("high salary", high_s, high),
                                  ("date", date_s, submitted)):
            if raw and value is None:
                warn(f"can't read {label} {raw!r}")
        period = salary_period(low, high, f"{low_s} {high_s} {notes}")
        record = dict(
            company=company, status=status, role=role or None, low_salary=low, high_salary=high,
            date_submitted=submitted, link=link or None, rejection_reason=reason or None,
            notes=notes or None, salary_period=period, clean_link=clean_link(link),
            job_key=job_key(link), sheet_row=n,
            import_key=_key(seen, _norm(company), _norm(role), job_key(link)),
        )
        for problem in problems(SimpleNamespace(**record)):
            if not (problem == "no date submitted" and date_s):  # already said it can't be read
                warn(problem)
        records.append(record)
    with Session(engine) as session, session.begin():
        _save(session, Application, records, result)
    return result


def import_queue(engine: Engine, path: Path) -> Result:
    rows = _read(path, 7)
    if not rows or rows[0][1:6] != ["Type", "Status", "Company", "Role", "Date Filled"]:
        raise SystemExit(f"{path}: columns don't match the Overnight Queue tab.")
    result, records, seen = Result(), [], Counter()
    for n, (link, type_, status, company, role, date_s, notes) in enumerate(rows[1:], start=2):
        if not link:
            continue
        if status and status not in QUEUE_STATUSES:
            result.warnings.append(f"queue row {n}: unknown status {status!r}")
        if date_s and not parse_date(date_s):
            result.warnings.append(f"queue row {n}: can't read date {date_s!r}")
        # Keyed on the link alone: company and role are filled in later.
        records.append(dict(
            link=link, type=type_ or None, status=status or None, company=company or None,
            role=role or None, date_filled=parse_date(date_s), notes=notes or None,
            clean_link=clean_link(link), job_key=job_key(link), sheet_row=n,
            import_key=_key(seen, "queue", job_key(link) or link),
        ))
    with Session(engine) as session, session.begin():
        _save(session, QueueItem, records, result)
    return result


def main() -> None:
    p = argparse.ArgumentParser(description="Import CSV exports of the job tracker sheet")
    p.add_argument("tracker", type=Path)
    p.add_argument("queue", type=Path, nargs="?")
    p.add_argument("--final", action="store_true",
                   help="last import: retire the sheet and refuse any later import")
    args = p.parse_args()
    if args.final and not args.queue:
        p.error("--final needs both the tracker and queue CSVs")
    engine = get_engine()
    results = [("Tracker", import_tracker(engine, args.tracker))]
    if args.queue:
        results.append(("Queue", import_queue(engine, args.queue)))
    for name, r in results:
        print(f"{name}: {r.added} added, {r.updated} updated, {r.unchanged} unchanged, "
              f"{r.missing} no longer in sheet"
              + (f", {r.kept} kept as edited in the app" if r.kept else ""))
        for w in r.warnings:
            print("  check", w)
    if args.final:
        retire_sheet(engine)
        print("Sheet retired. The database is now the only record.")


if __name__ == "__main__":
    main()
