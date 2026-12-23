"""Saving letters, angles and versions in the user's database."""

import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from jobapp.db import get_engine
from jobapp.letters.angle import parse_angle
from jobapp.letters.draft import Draft
from jobapp.letters.store import (approve, latest_angle, letter_for_application,
                                  link_to_application, list_letters, load_draft, new_letter,
                                  save_angle, save_version, used_sentences, versions)
from jobapp.models import Application
from jobapp.userdata import save_stock_sentences

FIXTURES = Path(__file__).parent / "fixtures"
LETTER = json.loads((FIXTURES / "letter.json").read_text(encoding="utf-8"))


@pytest.fixture
def session(tmp_path):
    engine = get_engine(f"sqlite:///{(tmp_path / 's.db').as_posix()}")
    with Session(engine) as s:
        yield s


def draft(**kw) -> Draft:
    return Draft(salutation=LETTER["salutation"], paragraphs=list(LETTER["paragraphs"]), **kw)


def test_a_letter_needs_a_company(session):
    with pytest.raises(ValueError):
        new_letter(session, "  ")


def test_tracker_row_gets_one_letter(session):
    app = Application(company="Example Health", role="Data Analyst",
                      status="Have Not Applied", link="https://jobs.lever.co/ex/1")
    session.add(app)
    session.flush()
    first = letter_for_application(session, app)
    assert (first.company, first.role, first.posting_url) == (
        "Example Health", "Data Analyst", "https://jobs.lever.co/ex/1")
    assert letter_for_application(session, app).id == first.id


def test_angle_keeps_its_fact_ids(session):
    letter = new_letter(session, "Example Health", "Data Analyst")
    angle = parse_angle((FIXTURES / "angle.md").read_text(encoding="utf-8"))
    angle.rows[0].fact_ids = ["lead_scoring"]
    save_angle(session, letter, angle, {"branch": "healthcare"})
    _, back, details = latest_angle(session, letter)
    assert back.rows[0].fact_ids == ["lead_scoring"] and details["branch"] == "healthcare"


def test_versions_count_up_and_round_trip(session):
    letter = new_letter(session, "Example Health")
    d = draft(fact_ids=["a"], confirm=["check this"], questions=["how many?"])
    v1 = save_version(session, letter, d)
    v2 = save_version(session, letter, d, note="shorter please")
    assert (v1.version, v2.version, v2.revision_note) == (1, 2, "shorter please")
    back = load_draft(v2)
    assert back.paragraphs == d.paragraphs and back.questions == ["how many?"]
    assert [v.version for v in versions(session, letter)] == [1, 2]


def test_only_one_version_is_approved(session):
    letter = new_letter(session, "Example Health")
    v1, v2 = save_version(session, letter, draft()), save_version(session, letter, draft())
    approve(session, v1, "a.pdf")
    approve(session, v2, "b.pdf")
    assert (v1.approved, v2.approved, letter.pdf_path) == (False, True, "b.pdf")
    assert list_letters(session)[0]["approved"] is True


def test_used_sentences_skip_drafts_and_the_letter_itself(session):
    save_stock_sentences(session, ["Thank you for your time."])
    mine, other = new_letter(session, "Mine"), new_letter(session, "Other")
    save_version(session, other, Draft("Hi,", ["Unsent draft sentence here."]))
    assert used_sentences(session) == ["Thank you for your time."]
    approve(session, save_version(session, other, Draft("Hi,", ["Approved line one. Two."])),
            None)
    approve(session, save_version(session, mine, Draft("Hi,", ["My own line."])), None)
    used = used_sentences(session, exclude_letter_id=mine.id)
    assert "Approved line one." in used and "Two." in used
    assert "My own line." not in used and "Unsent draft sentence here." not in used


def test_linking_moves_every_row(session):
    letter = new_letter(session, "Example Health")
    v = save_version(session, letter, draft())
    app = Application(company="Example Health", status="Have Not Applied")
    session.add(app)
    session.flush()
    link_to_application(session, letter, app)
    assert v.application_id == app.id == letter.application_id
