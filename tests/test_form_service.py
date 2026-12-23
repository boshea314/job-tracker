"""Form filling around the database, with made-up forms and a fake Claude."""

from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from jobapp import config
from jobapp.db import get_engine
from jobapp.forms import service
from jobapp.forms.chrome import chrome_path
from jobapp.letters.facts import EXAMPLES
from jobapp.tracker import add_application
from jobapp.models import Application, CoverLetter, FormRun, Letter, QueueItem, StatusHistory
from jobapp.userdata import import_facts_yaml, save_profile

from test_form_answers import PROFILE
from test_writer import FakeClaude, angle_reply, letter_reply

FORMS = Path(__file__).parent / "fixtures" / "forms"
pytestmark = pytest.mark.skipif(chrome_path() is None, reason="Google Chrome isn't installed")
POSTING = ("Example Health is hiring a Data Analyst to turn sales data into decisions and spot "
           "problems early with forecasting. You will own clear, trusted metrics and find the "
           "signal in messy data across our clinics. Pay: $100,000 - $140,000.")


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        yield b
        b.close()


def opener_for(browser, fixture, opened):
    @contextmanager
    def open_tab(url):
        opened.append(url)
        page = browser.new_page()
        page.goto((FORMS / fixture).as_uri())
        yield page
        page.close()
    return open_tab


@pytest.fixture
def engine(tmp_path, monkeypatch):
    e = get_engine(f"sqlite:///{(tmp_path / 'f.db').as_posix()}")
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4")
    with Session(e) as s, s.begin():
        import_facts_yaml(s, EXAMPLES / "facts.yaml")
        save_profile(s, PROFILE | {"resume_path": {"linux": str(resume), "windows": str(resume)}})
    config.set_letters_folder(tmp_path / "letters")
    monkeypatch.setattr(service, "posting_text", lambda link: POSTING)
    return e


def add_app(engine, link="https://job-boards.greenhouse.io/example/jobs/123"):
    with Session(engine) as s, s.begin():
        return add_application(s, company="Example Health", role="Data Analyst",
                               status="Have Not Applied", link=link).id


def add_queue(engine, link="https://jobs.ashbyhq.com/example/0f6c1d2e-1111-2222-3333-444455556666"):
    with Session(engine) as s, s.begin():
        return service.add_to_queue(s, link, "Example Co", "Analyst").id


def test_fill_from_tracker_then_user_submits(engine, browser):
    app_id, opened = add_app(engine), []
    fake = FakeClaude(angle_reply(), letter_reply())
    run_id = service.fill(engine, application_id=app_id,
                          opener=opener_for(browser, "greenhouse.html", opened),
                          backend_for=lambda s: fake)
    assert opened == ["https://job-boards.greenhouse.io/example/jobs/123"]
    with Session(engine) as s:
        run, app = s.get(FormRun, run_id), s.get(Application, app_id)
        assert run.outcome == "Filled - review" and run.submitted_at is None
        assert app.status == "Have Not Applied"          # filling never marks it submitted
        fields = {f["label"]: f for f in service.run_result(run)["fields"]}
        assert fields["Cover Letter"]["note"] == "Draft: review"
        assert run.letter_id is not None
        assert s.query(CoverLetter).filter_by(letter_id=run.letter_id).count() == 1
        assert not s.query(CoverLetter).filter_by(approved=True).count()
    with Session(engine) as s, s.begin():
        service.mark_submitted(s, run_id)
    with Session(engine) as s:
        app = s.get(Application, app_id)
        assert app.status == "Submitted - Pending Response" and app.date_submitted
        assert [h.new_status for h in s.query(StatusHistory).filter_by(application_id=app_id)
                .order_by(StatusHistory.id)] == ["Have Not Applied", "Submitted - Pending Response"]
        assert s.get(FormRun, run_id).submitted_at is not None


def test_fill_from_queue_creates_the_tracker_row_only_on_submit(engine, browser):
    queue_id = add_queue(engine)
    fake = FakeClaude(angle_reply(), letter_reply())
    run_id = service.fill(engine, queue_item_id=queue_id,
                          opener=opener_for(browser, "ashby.html", []),
                          backend_for=lambda s: fake)
    with Session(engine) as s:
        assert s.get(QueueItem, queue_id).status == "Filled - review tab"
        assert s.query(Application).count() == 0
    with Session(engine) as s, s.begin():
        app = service.mark_submitted(s, run_id)
        app_id, letter_id = app.id, s.get(FormRun, run_id).letter_id
    with Session(engine) as s:
        assert s.get(QueueItem, queue_id).status == "Logged in tracker"
        app = s.get(Application, app_id)
        assert (app.company, app.status) == ("Example Co", "Submitted - Pending Response")
        assert s.get(Letter, letter_id).application_id == app_id


def test_submitting_a_queue_job_already_in_the_tracker_reuses_its_row(engine, browser):
    link = "https://jobs.ashbyhq.com/example/0f6c1d2e-1111-2222-3333-444455556666"
    app_id = add_app(engine, link)
    queue_id = add_queue(engine, link)
    with Session(engine) as s, s.begin():
        service.set_letter_mode(s, "approved")
    run_id = service.fill(engine, queue_item_id=queue_id, opener=opener_for(browser, "ashby.html",
                                                                            []))
    with Session(engine) as s, s.begin():
        assert service.mark_submitted(s, run_id).id == app_id
    with Session(engine) as s:
        assert s.query(Application).count() == 1


def test_approved_only_mode_never_calls_claude(engine, browser):
    app_id = add_app(engine)
    with Session(engine) as s, s.begin():
        service.set_letter_mode(s, "approved")

    def no_claude(s):
        raise AssertionError("Claude must not be asked")
    run_id = service.fill(engine, application_id=app_id,
                          opener=opener_for(browser, "greenhouse.html", []), backend_for=no_claude)
    with Session(engine) as s:
        fields = {f["label"]: f for f in service.run_result(s.get(FormRun, run_id))["fields"]}
    assert fields["Cover Letter"]["status"] == "flagged"
    assert "Letters page" in fields["Cover Letter"]["note"]


def test_workday_is_never_opened(engine, browser):
    with Session(engine) as s, s.begin():
        queue_id = service.add_to_queue(s, "https://example.wd1.myworkdayjobs.com/x/job/1",
                                        "Example", "Analyst").id
    opened = []
    run_id = service.fill(engine, queue_item_id=queue_id,
                          opener=opener_for(browser, "greenhouse.html", opened))
    with Session(engine) as s:
        assert opened == []
        assert s.get(FormRun, run_id).outcome == "Not filled"
        assert s.get(QueueItem, queue_id).status == "Needs you"


def test_rows_list_queue_and_unsubmitted_tracker_fills(engine, browser):
    app_id, queue_id = add_app(engine), add_queue(engine)
    with Session(engine) as s, s.begin():
        service.set_letter_mode(s, "approved")
    run_id = service.fill(engine, application_id=app_id,
                          opener=opener_for(browser, "greenhouse.html", []))
    with Session(engine) as s:
        assert {(r.kind, r.id) for r in service.rows(s)} == {("queue", queue_id),
                                                             ("tracker", app_id)}
    with Session(engine) as s, s.begin():
        service.mark_submitted(s, run_id)
        service.skip(s, queue_id)
    with Session(engine) as s:
        assert service.rows(s) == []
        assert len(service.rows(s, show_all=True)) == 2
