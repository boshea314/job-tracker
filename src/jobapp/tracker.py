"""Read and change applications for the Tracker page. Every write goes through here."""

from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .boards import board, role_family
from .constants import PAY_PERIODS, REJECTION_REASONS, STATUSES
from .links import clean_link, job_key
from .models import Application, StatusHistory
from .quality import match_key, salary_period

# Fields shown in the grid, in the sheet's column order, with their headers.
SHEET_COLUMNS = {
    "company": "Company",
    "status": "Application Status",
    "role": "Role",
    "low_salary": "Low Salary",
    "high_salary": "High Salary",
    "date_submitted": "Date Submitted",
    "link": "Link to Job Req",
    "rejection_reason": "Rejection Reason",
    "notes": "Notes/Contact",
}
EDITABLE = set(SHEET_COLUMNS) | {"salary_period"}


def load_frame(session: Session, include_missing: bool = False) -> pd.DataFrame:
    query = select(Application).order_by(Application.date_submitted.desc().nulls_last(),
                                         Application.id.desc())
    if not include_missing:
        query = query.where(Application.missing_from_sheet.is_(False))
    df = pd.DataFrame([row_dict(a) for a in session.scalars(query)], columns=FRAME_COLUMNS)
    for col in ("low_salary", "high_salary"):
        df[col] = df[col].map(lambda v: float(v) if v is not None else None).astype("float64")
    return df


FRAME_COLUMNS = ["id", *SHEET_COLUMNS, "salary_period", "board", "family", "sheet_row",
                 "job_key", "missing_from_sheet"]


def row_dict(a: Application) -> dict[str, Any]:
    """One application as a frame row: stored fields plus the computed board and family."""
    return {
        "id": a.id,
        **{f: getattr(a, f) for f in SHEET_COLUMNS},
        "salary_period": a.salary_period,
        "board": board(a.link),
        "family": role_family(a.role),
        "sheet_row": a.sheet_row,
        "job_key": a.job_key,
        "missing_from_sheet": a.missing_from_sheet,
    }


@dataclass
class Filters:
    """What the Tracker shows. Empty sets and None mean "don't filter on this"."""
    statuses: set[str] = dc_field(default_factory=set)
    date_from: date | None = None
    date_to: date | None = None
    search: str = ""
    boards: set[str] = dc_field(default_factory=set)
    pay: str = "all"  # "all", "year", "hour" or "none"
    salary_min: float | None = None
    salary_max: float | None = None


def filter_frame(df: pd.DataFrame, f: Filters) -> pd.DataFrame:
    out = df
    if f.statuses:
        out = out[out["status"].isin(f.statuses)]
    if f.date_from or f.date_to:
        lo, hi = f.date_from or date.min, f.date_to or date.max
        out = out[out["date_submitted"].map(lambda d: d is not None and not pd.isna(d)
                                            and lo <= d <= hi)]
    if f.search.strip():
        s = f.search.strip().lower()
        hit = (out["company"].fillna("").str.lower().str.contains(s, regex=False)
               | out["role"].fillna("").str.lower().str.contains(s, regex=False))
        out = out[hit]
    if f.boards:
        out = out[out["board"].isin(f.boards)]
    if f.pay == "none":
        out = out[out["salary_period"].isna()]
    elif f.pay in ("year", "hour"):
        out = out[out["salary_period"] == f.pay]
        top = out[["low_salary", "high_salary"]].max(axis=1)
        bottom = out[["low_salary", "high_salary"]].min(axis=1)
        if f.salary_min is not None:
            out = out[top >= f.salary_min]
            bottom = bottom[out.index]
        if f.salary_max is not None:
            out = out[bottom <= f.salary_max]
    return out


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, float) and pd.isna(value)) or (
        isinstance(value, str) and not value.strip()) or value is pd.NaT


def _money(value: Any) -> Decimal | None:
    if _blank(value):
        return None
    try:
        return Decimal(str(value).replace("$", "").replace(",", "").strip()).quantize(
            Decimal("0.01"))
    except InvalidOperation:
        raise ValueError(f"{value!r} isn't an amount") from None


def _date(value: Any) -> date | None:
    if _blank(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        if "/" in text:  # the sheet's MM/DD/YYYY
            return datetime.strptime(text, "%m/%d/%Y").date()
        return date.fromisoformat(text[:10])
    except ValueError:
        raise ValueError(f"{text!r} isn't a date; use MM/DD/YYYY") from None


def _clean(field: str, value: Any) -> Any:
    """Turn a value from the grid or the form into what the database stores."""
    if field in ("low_salary", "high_salary"):
        return _money(value)
    if field == "date_submitted":
        return _date(value)
    text = None if _blank(value) else str(value).strip()
    if field == "company" and not text:
        raise ValueError("Company can't be blank")
    if field == "status" and text not in STATUSES:
        raise ValueError(f"{text!r} isn't one of the sheet's statuses")
    if field == "rejection_reason" and text is not None and text not in REJECTION_REASONS:
        raise ValueError(f"{text!r} isn't one of the sheet's rejection reasons")
    if field == "salary_period" and text is not None and text not in PAY_PERIODS:
        raise ValueError(f"Pay must be one of {PAY_PERIODS}")
    return text


def _apply(app: Application, changes: dict[str, Any]) -> None:
    for field, value in changes.items():
        setattr(app, field, value)
    if "link" in changes:
        app.clean_link, app.job_key = clean_link(app.link), job_key(app.link)
    if changes.keys() & {"low_salary", "high_salary"} and "salary_period" not in changes:
        if app.low_salary is None and app.high_salary is None:
            app.salary_period = None
        elif app.salary_period is None:
            app.salary_period = salary_period(app.low_salary, app.high_salary, app.notes or "")


def update_application(session: Session, app_id: int, changes: dict[str, Any]) -> Application:
    """Save edits to one row. Raises ValueError, changing nothing, if a value is invalid."""
    unknown = changes.keys() - EDITABLE
    if unknown:
        raise ValueError(f"Can't edit {sorted(unknown)}")
    app = session.get(Application, app_id)
    if app is None:
        raise ValueError(f"No application {app_id}")
    cleaned = {f: _clean(f, v) for f, v in changes.items()}
    cleaned = {f: v for f, v in cleaned.items() if getattr(app, f) != v}
    if not cleaned:
        return app
    if "status" in cleaned:
        session.add(StatusHistory(application_id=app.id, old_status=app.status,
                                  new_status=cleaned["status"]))
    _apply(app, cleaned)
    app.edited_in_app = True
    return app


@dataclass
class Duplicate:
    reason: str
    app: Application


def find_duplicates(session: Session, link: str | None, company: str | None,
                    role: str | None) -> list[Duplicate]:
    """Same job key first; if none, the same company and role (ignoring Sr./Senior)."""
    key = job_key(link)
    if key:
        same = session.scalars(select(Application).where(Application.job_key == key)).all()
        if same:
            return [Duplicate("same job link", a) for a in same]
    if company and role:
        wanted = match_key(company, role)
        return [Duplicate("same company and role", a)
                for a in session.scalars(select(Application))
                if match_key(a.company, a.role) == wanted]
    return []


def add_application(session: Session, **values: Any) -> Application:
    """Add a job the user entered. The user chooses the status; nothing here marks it submitted."""
    unknown = values.keys() - EDITABLE
    if unknown:
        raise ValueError(f"Can't set {sorted(unknown)}")
    if "status" not in values:
        raise ValueError("Choose a status")
    cleaned = {f: _clean(f, v) for f, v in values.items()}
    app = Application(company=cleaned.pop("company", None) or _clean("company", None),
                      status=cleaned.pop("status"), edited_in_app=True)
    _apply(app, cleaned | ({"link": None} if "link" not in cleaned else {}))
    session.add(app)
    session.flush()
    session.add(StatusHistory(application_id=app.id, new_status=app.status))
    return app


def save_grid_edits(session_factory, ids: list[int], edited_rows: dict) -> tuple[int, list[str]]:
    """Save the grid's `edited_rows` ({row position: {field: value}}), one row at a time.

    A bad value in one row is reported and skipped; the other rows still save.
    """
    saved, errors = 0, []
    for pos, changes in edited_rows.items():
        app_id = ids[int(pos)]
        try:
            with session_factory() as s, s.begin():
                update_application(s, app_id, changes)
            saved += 1
        except ValueError as e:
            errors.append(f"row {int(pos) + 1}: {e}")
    return saved, errors
