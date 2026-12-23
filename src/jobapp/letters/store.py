"""Saving letters: one Letter per job, with its angles and every version."""

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp.models import Application, CoverLetter, Letter, Positioning, now
from jobapp.userdata import get_stock_sentences

from .angle import Angle, parse_angle, to_markdown
from .check import sentences
from .draft import Draft


def new_letter(session: Session, company: str, role: str | None = None, *,
               application_id: int | None = None, posting_text: str | None = None,
               posting_url: str | None = None) -> Letter:
    company = (company or "").strip()
    if not company:
        raise ValueError("A letter needs a company.")
    letter = Letter(company=company, role=(role or "").strip() or None,
                    application_id=application_id, posting_text=posting_text,
                    posting_url=posting_url)
    session.add(letter)
    session.flush()
    return letter


def letter_for_application(session: Session, app: Application) -> Letter:
    """The job's letter, made on first use from the tracker row."""
    found = session.scalar(select(Letter).where(Letter.application_id == app.id)
                           .order_by(Letter.id.desc()))
    return found or new_letter(session, app.company, app.role, application_id=app.id,
                               posting_url=app.link)


def link_to_application(session: Session, letter: Letter, app: Application | None) -> None:
    letter.application_id = app.id if app else None
    for row in (*angles(session, letter), *versions(session, letter)):
        row.application_id = letter.application_id


def save_angle(session: Session, letter: Letter, angle: Angle,
               details: dict[str, Any] | None = None) -> Positioning:
    details = dict(details or {})
    details["row_fact_ids"] = [r.fact_ids for r in angle.rows]
    row = Positioning(letter_id=letter.id, application_id=letter.application_id,
                      posting_text=letter.posting_text, angle_markdown=to_markdown(angle),
                      details_json=json.dumps(details, ensure_ascii=False))
    session.add(row)
    letter.updated_at = now()
    session.flush()
    return row


def load_angle(row: Positioning) -> tuple[Angle, dict[str, Any]]:
    angle = parse_angle(row.angle_markdown)
    details = json.loads(row.details_json or "{}")
    for r, ids in zip(angle.rows, details.get("row_fact_ids", [])):
        r.fact_ids = list(ids)
    return angle, details


def angles(session: Session, letter: Letter) -> list[Positioning]:
    return list(session.scalars(select(Positioning).where(Positioning.letter_id == letter.id)
                                .order_by(Positioning.id)))


def latest_angle(session: Session, letter: Letter) -> tuple[Positioning, Angle, dict] | None:
    rows = angles(session, letter)
    if not rows:
        return None
    angle, details = load_angle(rows[-1])
    return rows[-1], angle, details


def save_version(session: Session, letter: Letter, draft: Draft, *,
                 positioning: Positioning | None = None, note: str | None = None) -> CoverLetter:
    last = session.scalar(select(func.max(CoverLetter.version))
                          .where(CoverLetter.letter_id == letter.id)) or 0
    row = CoverLetter(letter_id=letter.id, application_id=letter.application_id,
                      version=last + 1, positioning_id=positioning.id if positioning else None,
                      salutation=draft.salutation, body=draft.body,
                      fact_ids=json.dumps(draft.fact_ids),
                      confirm_json=json.dumps({"confirm": draft.confirm,
                                               "questions": draft.questions},
                                              ensure_ascii=False),
                      revision_note=note or None)
    session.add(row)
    letter.updated_at = now()
    session.flush()
    return row


def load_draft(row: CoverLetter) -> Draft:
    extra = json.loads(row.confirm_json or "{}")
    return Draft(salutation=row.salutation or "", paragraphs=Draft.split(row.body),
                 fact_ids=json.loads(row.fact_ids or "[]"),
                 confirm=list(extra.get("confirm", [])),
                 questions=list(extra.get("questions", [])))


def versions(session: Session, letter: Letter) -> list[CoverLetter]:
    return list(session.scalars(select(CoverLetter).where(CoverLetter.letter_id == letter.id)
                                .order_by(CoverLetter.version)))


def approve(session: Session, version: CoverLetter, pdf_path: str | None) -> None:
    """Mark one version approved (and only that one) and remember its PDF."""
    for row in session.scalars(select(CoverLetter)
                               .where(CoverLetter.letter_id == version.letter_id)):
        row.approved = row.id == version.id
    letter = session.get(Letter, version.letter_id)
    letter.pdf_path = pdf_path
    letter.updated_at = now()


def used_sentences(session: Session, exclude_letter_id: int | None = None) -> list[str]:
    """Sentences a new letter mustn't repeat: the user's list plus every other letter's.

    Each other letter counts once: its approved version, or else its latest draft, so
    several letters written before any is approved still don't echo each other. The
    letter being written is left out, so revising it doesn't trip on its own sentences.
    """
    used = list(get_stock_sentences(session))
    chosen: dict[int, CoverLetter] = {}
    for row in session.scalars(select(CoverLetter).where(CoverLetter.letter_id.is_not(None))
                               .order_by(CoverLetter.version)):
        if row.letter_id == exclude_letter_id:
            continue
        held = chosen.get(row.letter_id)
        if held is None or not held.approved:
            chosen[row.letter_id] = row  # later versions win until one is approved
    bodies = [r.body for r in chosen.values()]
    bodies += session.scalars(select(CoverLetter.body).where(  # older rows with no letter
        CoverLetter.letter_id.is_(None), CoverLetter.approved.is_(True)))
    for body in bodies:
        used += sentences(body.replace("\n\n", " "))
    return used


def list_letters(session: Session) -> list[dict[str, Any]]:
    """One line per letter for the Letters page, newest first."""
    out = []
    for letter in session.scalars(select(Letter).order_by(Letter.updated_at.desc())):
        rows = versions(session, letter)
        out.append({"id": letter.id, "company": letter.company, "role": letter.role or "",
                    "application_id": letter.application_id, "versions": len(rows),
                    "approved": any(r.approved for r in rows), "pdf_path": letter.pdf_path,
                    "updated_at": letter.updated_at})
    return out

