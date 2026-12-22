"""Database schema. Mirrors the Google Sheet, with typed extras beside each raw column."""

import os
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import (DDL, ForeignKey, Numeric, String, Text, create_engine, event, false,
                        inspect, text)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "jobapp.db"


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Application(Base):
    __tablename__ = "applications"
    id: Mapped[int] = mapped_column(primary_key=True)
    # Sheet columns A-I
    company: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(80), index=True)
    role: Mapped[str | None] = mapped_column(String(300))
    low_salary: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    high_salary: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    date_submitted: Mapped[date | None] = mapped_column(index=True)
    link: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(Text)
    # Derived
    salary_period: Mapped[str | None] = mapped_column(String(8))  # "year" or "hour"
    clean_link: Mapped[str | None] = mapped_column(Text)
    job_key: Mapped[str | None] = mapped_column(Text, index=True)  # not unique on purpose
    # Import bookkeeping
    import_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    sheet_row: Mapped[int | None]
    missing_from_sheet: Mapped[bool] = mapped_column(default=False)
    # Set when the user edits the row in the app; trial imports then leave it alone.
    edited_in_app: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class StatusHistory(Base):
    __tablename__ = "status_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    old_status: Mapped[str | None] = mapped_column(String(80))
    new_status: Mapped[str] = mapped_column(String(80))
    changed_at: Mapped[datetime] = mapped_column(default=now)


class QueueItem(Base):
    __tablename__ = "overnight_queue"
    id: Mapped[int] = mapped_column(primary_key=True)
    # Sheet columns A-G
    link: Mapped[str] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str | None] = mapped_column(String(40), index=True)
    company: Mapped[str | None] = mapped_column(String(300))
    role: Mapped[str | None] = mapped_column(String(300))
    date_filled: Mapped[date | None]
    notes: Mapped[str | None] = mapped_column(Text)
    clean_link: Mapped[str | None] = mapped_column(Text)
    job_key: Mapped[str | None] = mapped_column(Text, index=True)
    import_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    sheet_row: Mapped[int | None]
    missing_from_sheet: Mapped[bool] = mapped_column(default=False)


class Setting(Base):
    """App-wide flags, such as when the sheet was retired."""
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Positioning(Base):
    """The angle a letter is built on: themes, two stories, hook, through-line."""
    __tablename__ = "positionings"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"))
    queue_item_id: Mapped[int | None] = mapped_column(ForeignKey("overnight_queue.id"))
    posting_text: Mapped[str | None] = mapped_column(Text)
    angle_markdown: Mapped[str] = mapped_column(Text)
    details_json: Mapped[str | None] = mapped_column(Text)  # contact, branch, terms, fact ids
    created_at: Mapped[datetime] = mapped_column(default=now)


class CoverLetter(Base):
    __tablename__ = "cover_letters"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"))
    queue_item_id: Mapped[int | None] = mapped_column(ForeignKey("overnight_queue.id"))
    version: Mapped[int] = mapped_column(default=1)
    positioning_id: Mapped[int | None] = mapped_column(ForeignKey("positionings.id"))
    salutation: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)  # paragraphs separated by a blank line
    fact_ids: Mapped[str | None] = mapped_column(Text)
    confirm_json: Mapped[str | None] = mapped_column(Text)  # items to confirm, open questions
    revision_note: Mapped[str | None] = mapped_column(Text)
    approved: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


class FormRun(Base):
    __tablename__ = "form_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    queue_item_id: Mapped[int] = mapped_column(ForeignKey("overnight_queue.id"))
    site: Mapped[str | None] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(40))
    fields_json: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(default=now)


# Same columns, names and order as the sheet's "Tracking Template" tab.
_VIEW_SQL = """
CREATE VIEW tracking_template AS
SELECT company AS "Column 1", status AS "Application Status", role AS "Role",
       low_salary AS "Low Salary", high_salary AS "High Salary",
       date_submitted AS "Date Submitted", link AS "Link to Job Req",
       rejection_reason AS "Rejection Reason", notes AS "Notes/Contact"
FROM applications WHERE NOT missing_from_sheet
"""
# Runs only when the applications table is first created.
event.listen(Application.__table__, "after_create", DDL(_VIEW_SQL))


def get_engine(url: str | None = None) -> Engine:
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        DEFAULT_DB.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{DEFAULT_DB.as_posix()}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    _add_new_columns(engine)
    return engine


def _add_new_columns(engine: Engine) -> None:
    """Add columns introduced after a database was created. Only for columns with a default."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            have = {c["name"] for c in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name in have or col.server_default is None:
                    continue
                kind = col.type.compile(dialect=engine.dialect)
                default = col.server_default.arg.compile(dialect=engine.dialect)
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {kind} '
                                  f'NOT NULL DEFAULT {default}'))
