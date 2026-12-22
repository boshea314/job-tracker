"""Row checks shared by the importer and the Insights page's data-quality list."""

import re
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from typing import Any, Protocol

from .constants import NOT_APPLIED_STATUSES, REJECTION_REASONS, STATUSES
from .links import clean_link


class Row(Protocol):
    company: str
    status: str
    role: str | None
    low_salary: Decimal | None
    high_salary: Decimal | None
    date_submitted: Any
    link: str | None
    rejection_reason: str | None
    notes: str | None
    salary_period: str | None


def salary_period(low: Decimal | None, high: Decimal | None, text: str = "") -> str | None:
    amounts = [a for a in (low, high) if a]
    if not amounts:
        return None
    if re.search(r"hourly|/\s*(hr|hour)\b", text, re.I) or max(amounts) < 1000:
        return "hour"
    return "year"


def problems(row: Row) -> list[str]:
    """What looks wrong with one application, in plain words."""
    found = []
    if row.date_submitted is None and row.status not in NOT_APPLIED_STATUSES:
        found.append("no date submitted")
    if not row.role:
        found.append("no role")
    if row.status not in STATUSES:
        found.append(f"unknown status {row.status!r}")
    if row.rejection_reason and row.rejection_reason not in REJECTION_REASONS:
        found.append(f"unknown rejection reason {row.rejection_reason!r}")
    if row.link and not clean_link(row.link):
        found.append(f"link isn't a URL: {row.link!r}")
    low, high = row.low_salary, row.high_salary
    if low is not None and high is not None and low > high:
        found.append(f"low salary {low} is above high salary {high}")
    top = max(low or 0, high or 0)
    if row.salary_period == "hour" and top >= 100 and "hourly" not in (row.notes or "").lower():
        found.append(f"{low}-{high} read as hourly; could be missing 'K'")
    if row.salary_period == "year" and any(a is not None and a < 1000 for a in (low, high)):
        found.append(f"salary range looks wrong: {low}-{high}")
    return found


def _norm(text: str | None) -> str:
    return re.sub(r"\W+", " ", (text or "").lower()).strip()


def shared_links(rows: Iterable[Any]) -> dict[int, str]:
    """Rows whose job key is shared, by id. Kept on purpose; listed so the user can check them."""
    groups: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        if r.job_key:
            groups[r.job_key].append(r)
    found = {}
    for group in groups.values():
        if len(group) < 2:
            continue
        for r in group:
            others = [o for o in group if o is not r]
            same = [o for o in others if _norm(o.company) == _norm(r.company)
                    and _norm(o.role) == _norm(r.role)]
            if same:
                found[r.id] = "same posting appears more than once"
            elif any(_norm(o.company) != _norm(r.company) for o in others):
                names = sorted({o.company for o in others})
                found[r.id] = f"shares a link with {', '.join(names)}; one may be pasted wrong"
    return found


def match_key(company: str | None, role: str | None) -> str:
    """Company + role ignoring case, punctuation and Sr./Senior, for duplicate checks."""
    words = [w for w in _norm(role).split() if w not in {"sr", "senior"}]
    return f"{_norm(company)}|{' '.join(words)}"


def data_quality(df):
    """Every problem in a frame from `tracker.load_frame`, one row per problem."""
    import pandas as pd
    from types import SimpleNamespace

    shared = shared_links(df.itertuples())
    issues = []
    for r in df.itertuples():
        row = SimpleNamespace(**{k: (None if not isinstance(v, str) and pd.isna(v) else v)
                                 for k, v in r._asdict().items()})
        for p in problems(row) + ([shared[r.id]] if r.id in shared else []):
            issues.append({"sheet row": row.sheet_row, "company": r.company, "role": row.role,
                           "problem": p})
    out = pd.DataFrame(issues, columns=["sheet row", "company", "role", "problem"])
    return out.sort_values("sheet row", na_position="last", ignore_index=True)
