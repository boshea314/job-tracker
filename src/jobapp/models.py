"""Database schema. Mirrors the Google Sheet, with typed extras beside each raw column."""

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String, Text, false
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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


class Letter(Base):
    """One job's cover letter: its posting, angles and every version written."""
    __tablename__ = "letters"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"))
    company: Mapped[str] = mapped_column(String(300))
    role: Mapped[str | None] = mapped_column(String(300))
    posting_text: Mapped[str | None] = mapped_column(Text)
    posting_url: Mapped[str | None] = mapped_column(Text)
    pdf_path: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class Positioning(Base):
    """The angle a letter is built on: themes, two stories, hook, through-line."""
    __tablename__ = "positionings"
    id: Mapped[int] = mapped_column(primary_key=True)
    letter_id: Mapped[int | None] = mapped_column(ForeignKey("letters.id"), index=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"))
    queue_item_id: Mapped[int | None] = mapped_column(ForeignKey("overnight_queue.id"))
    posting_text: Mapped[str | None] = mapped_column(Text)
    angle_markdown: Mapped[str] = mapped_column(Text)
    details_json: Mapped[str | None] = mapped_column(Text)  # contact, branch, terms, fact ids
    created_at: Mapped[datetime] = mapped_column(default=now)


class CoverLetter(Base):
    __tablename__ = "cover_letters"
    id: Mapped[int] = mapped_column(primary_key=True)
    letter_id: Mapped[int | None] = mapped_column(ForeignKey("letters.id"), index=True)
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
    """One fill of one application form: what went where, and whether the user submitted."""
    __tablename__ = "form_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    queue_item_id: Mapped[int | None] = mapped_column(ForeignKey("overnight_queue.id"))
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"),
                                                       index=True)
    letter_id: Mapped[int | None] = mapped_column(ForeignKey("letters.id"))
    site: Mapped[str | None] = mapped_column(String(40))
    url: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(40))
    fields_json: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(default=now)
    # Set only by the user's "I submitted this" button (rule 3).
    submitted_at: Mapped[datetime | None]


class Profile(Base):
    """The user's own details for forms and letters. One row; `data` is JSON."""
    __tablename__ = "profile"
    id: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class FactRow(Base):
    """One fact letters may use. Same fields as examples/facts.yaml."""
    __tablename__ = "facts"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    position: Mapped[int] = mapped_column(default=0)
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(Text)  # "where" in the YAML
    text: Mapped[str] = mapped_column(Text)
    numbers: Mapped[str] = mapped_column(Text, default="[]")  # JSON list
    only_for: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(Text)
    question: Mapped[str | None] = mapped_column(Text)


class StockSentence(Base):
    """A sentence already used in a letter; new letters must not repeat it."""
    __tablename__ = "stock_sentences"
    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(Text)


# The view `tracking_template` (the sheet's columns, names and order) is created by the
# baseline migration, not by SQLAlchemy.
