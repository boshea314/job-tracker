"""Fill the made-up site forms in headless Chrome. Nothing may ever submit."""

import re
from pathlib import Path

import pytest

from jobapp.forms.answers import Job
from jobapp.forms.chrome import chrome_path
from jobapp.forms.page import FILLED, FLAGGED, LetterFill, SubmitRefused, _safe_click, fill_page

from test_form_answers import PROFILE

FORMS = Path(__file__).parent / "fixtures" / "forms"
pytestmark = pytest.mark.skipif(chrome_path() is None, reason="Google Chrome isn't installed")


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        yield b
        b.close()


@pytest.fixture
def page(browser):
    pg = browser.new_page()
    yield pg
    pg.close()


@pytest.fixture
def resume(tmp_path):
    f = tmp_path / "Alex Example Resume.pdf"
    f.write_bytes(b"%PDF-1.4 made up")
    return f


def open_form(page, name):
    page.goto((FORMS / name).as_uri())
    return page


def by_label(result, start):
    return next(f for f in result.fields if f.label.lower().startswith(start.lower()))


def no_letter(kind):
    return None


def test_greenhouse(page, resume, tmp_path):
    pdf = tmp_path / "Example Health Cover Letter - Alex Example.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    letters = lambda kind: LetterFill(pdf=pdf, source="approved letter")  # noqa: E731
    job = Job("Example Health", "Data Analyst", "https://job-boards.greenhouse.io/example/jobs/1",
              "Pay: $100,000 - $140,000")
    r = fill_page(open_form(page, "greenhouse.html"), "Greenhouse", PROFILE, job, resume, letters)
    assert r.outcome == "Filled - review", r.reasons
    assert page.input_value("#first_name") == "Alex"
    assert page.input_value("#question_2") == "$116,000"
    assert by_label(r, "Country").status == FILLED
    assert page.locator(".single-value").nth(0).inner_text() == "United States"
    loc = by_label(r, "Location")   # two Springfields and no state saved: left for the user
    assert loc.status == FLAGGED and "several" in loc.note
    assert by_label(r, "Are you legally").value == "Yes"
    assert by_label(r, "Gender").value == "Female"
    assert by_label(r, "How many years").status == FLAGGED
    assert by_label(r, "I acknowledge").status == FLAGGED
    assert page.locator(".single-value").nth(2).inner_text() == ""   # consent never chosen
    assert by_label(r, "Resume").status == FILLED            # box replaced by the file name
    assert resume.name in page.inner_text("body")
    assert by_label(r, "Cover Letter").status == FILLED
    assert page.evaluate("window.SUBMITTED") is False and r.blocked == []
    assert "Some required questions are left for you." in r.reasons


def test_state_settles_which_city(page, resume):
    profile = PROFILE | {"mailing_address": {"state": "MO"}}
    r = fill_page(open_form(page, "greenhouse.html"), "Greenhouse", profile,
                  Job("E", None, None), resume, no_letter)
    assert by_label(r, "Location").value == "Springfield, Missouri, United States"


def test_lever(page, resume):
    job = Job("Example Freight", "Operations Analyst", "https://jobs.lever.co/example/x")
    r = fill_page(open_form(page, "lever.html"), "Lever", PROFILE, job, resume, no_letter)
    assert page.input_value("input[name=name]") == "Alex Example"
    assert page.input_value("input[name=location]") == "Springfield"
    assert page.is_checked("input[value=No]")
    assert by_label(r, "Veteran").value == "Decline to self-identify"
    assert not page.is_checked("input[type=checkbox]")
    assert page.input_value("textarea") == ""   # "Additional information" isn't guessed
    assert page.evaluate("window.SUBMITTED") is False


def test_ashby_with_a_draft_letter(page, resume):
    letters = lambda kind: LetterFill(text="Dear team,\n\nA letter.", source="draft letter",  # noqa
                                      draft=True)
    job = Job("Example Co", "Analyst", "https://jobs.ashbyhq.com/example/x")
    r = fill_page(open_form(page, "ashby.html"), "Ashby", PROFILE, job, resume, letters)
    assert page.input_value("#_systemfield_name") == "Alex Example"
    assert page.locator("button._active").inner_text() == "Yes"
    assert page.input_value("#cl").startswith("Dear team")
    assert r.letter_draft and by_label(r, "Cover letter").note == "Draft: review"
    assert by_label(r, "What's the most impressive").status == FLAGGED
    assert page.input_value("#why") == ""
    # Ashby's "Upload File" buttons are submit buttons: never clicked.
    assert page.evaluate("window.SUBMITTED") is False


def test_sign_in_page_needs_you(page, resume):
    r = fill_page(open_form(page, "signin.html"), "Other", PROFILE, Job("X", None, None),
                  resume, no_letter)
    assert r.outcome == "Needs you" and "sign in" in r.reasons[0]
    assert r.fields == []


def test_guard_blocks_submits_while_filling(page, resume):
    open_form(page, "greenhouse.html")
    from jobapp.forms.page import GUARD
    page.evaluate(GUARD)
    with pytest.raises(SubmitRefused):
        _safe_click(page, page.locator("button[type=submit]"))
    page.evaluate("document.getElementById('application-form').requestSubmit()")
    page.evaluate("document.querySelector('button[type=submit]').click()")
    assert page.evaluate("window.SUBMITTED") is False
    assert page.evaluate("window.__jobapp.blocked") == ["requestSubmit", "click"]
    page.evaluate("window.__jobapp.on = false")   # handed back: the user can submit
    page.evaluate("document.querySelector('button[type=submit]').click()")
    assert page.evaluate("window.SUBMITTED") is True


def test_no_code_can_submit():
    """Rule 1, checked in the source: one guarded click, no Enter, no submit calls."""
    src = Path(__file__).parents[1] / "src" / "jobapp"
    for py in src.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        assert not re.search(r"\.(submit|request_?submit)\(", text, re.I), py
        for call in re.findall(r"\.press\(([^)]*)\)", text):
            assert call.strip() == '"Escape"', (py, call)
        assert not re.search(r"""["']Enter["']""", text), py
        if py.name == "page.py":
            clicks = re.findall(r"\.click\(", text)
            assert len(clicks) == 1 and "locator.click(timeout=5000)" in text, py
        else:
            assert "locator.click(" not in text and ".click(timeout" not in text, py
