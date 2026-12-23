"""The letter screens' steps, end to end with a fake Claude and the made-up facts."""

import pytest
from pypdf import PdfReader
from sqlalchemy.orm import Session

from jobapp import config
from jobapp.db import get_engine
from jobapp.letters import service
from jobapp.letters.draft import Draft
from jobapp.letters.facts import EXAMPLES
from jobapp.letters.writer import write_angle, write_letter
from jobapp.models import Application
from jobapp.userdata import get_facts, import_facts_yaml, save_profile

from test_writer import POSTING, FakeClaude, angle_reply, letter_reply


@pytest.fixture
def session(tmp_path):
    with Session(get_engine(f"sqlite:///{(tmp_path / 'l.db').as_posix()}")) as s:
        import_facts_yaml(s, EXAMPLES / "facts.yaml")
        save_profile(s, {"name": {"first": "Alex", "last": "Example"}})
        app = Application(company="Example Health", role="Data Analyst",
                          status="Have Not Applied",
                          link="https://job-boards.greenhouse.io/examplehealth/jobs/1234567")
        s.add(app)
        s.flush()
        yield s


def run_letter(session):
    app_id = session.query(Application).one().id
    letter_id = service.open_for_application(session, app_id)
    service.set_posting(session, letter_id, POSTING)
    job = service.angle_job(session, letter_id)
    service.save_angle_result(session, letter_id, write_angle(
        FakeClaude(angle_reply()), job.posting, job.facts, company=job.company, role=job.role))
    lj = service.letter_job(session, letter_id)
    result = write_letter(FakeClaude(letter_reply()), lj.angle, lj.details, lj.facts, lj.used)
    version = service.save_letter_result(session, letter_id, result, lj.positioning_id)
    return letter_id, version


def test_tracker_row_to_approved_pdf(session, tmp_path):
    letter_id, version = run_letter(session)
    assert version.version == 1 and version.positioning_id is not None
    pdf = service.approve_version(session, version.id, tmp_path / "out")
    assert pdf.name == "Example Health Cover Letter - Alex Example.pdf"
    assert "Example Health" in PdfReader(pdf).pages[0].extract_text()
    assert version.approved


def test_pdf_goes_to_the_folder_set_on_this_computer(session, tmp_path):
    config.set_letters_folder(tmp_path / "Letters here")
    assert config.letters_folder() == tmp_path / "Letters here"
    _, version = run_letter(session)
    assert service.approve_version(session, version.id).parent == tmp_path / "Letters here"


def test_approve_needs_a_name(session, tmp_path):
    save_profile(session, {})
    _, version = run_letter(session)
    with pytest.raises(ValueError, match="Profile"):
        service.approve_version(session, version.id, tmp_path)


def test_letter_needs_an_angle_first(session):
    letter_id = service.open_for_application(session, session.query(Application).one().id)
    with pytest.raises(ValueError, match="angle"):
        service.letter_job(session, letter_id)


def test_hand_edit_becomes_a_version_and_is_rechecked(session):
    letter_id, v1 = run_letter(session)
    draft = Draft("Dear Example Health Hiring Team,", ["I am passionate about data."])
    v2 = service.save_manual_edit(session, letter_id, draft)
    assert v2.version == 2 and v2.revision_note == "edited by hand"
    report = service.recheck(session, letter_id, draft)
    assert any("passionate" in f for f in report.fails) and report.needs_detail


def test_edited_angle_keeps_branch_and_terms(session):
    letter_id, _ = run_letter(session)
    lj = service.letter_job(session, letter_id)
    lj.angle.corrections = "Lead with the forecasting story"
    service.save_edited_angle(session, letter_id, lj.angle)
    again = service.letter_job(session, letter_id)
    assert again.angle.corrections == "Lead with the forecasting story"
    assert again.details["branch"] == "healthcare" and again.positioning_id > lj.positioning_id
    assert again.angle.rows[0].fact_ids == ["prospecting"]


def test_answer_becomes_an_approved_fact(session):
    fact = service.add_answer_as_fact(
        session, "Trained 6 new analysts on the forecasting reports", "Northwind Media")
    saved = get_facts(session)[fact.id]
    assert saved.status == "ok" and saved.numbers == ("6",)
    assert saved.text == "Trained 6 new analysts on the forecasting reports"
    assert "Northwind Media" in service.known_places(session)
    with pytest.raises(ValueError):
        service.add_answer_as_fact(session, "  ", "Northwind Media")
