"""The Letters page, headless, with a fake Claude. Background work runs straight away."""

import pytest
from PySide6.QtWidgets import QMessageBox
from sqlalchemy.orm import Session

from jobapp.db import get_engine
from jobapp.desktop import letters_view
from jobapp.letters.facts import EXAMPLES
from jobapp.models import Application, CoverLetter
from jobapp.userdata import get_facts, import_facts_yaml, save_profile

from test_writer import POSTING, FakeClaude, angle_reply, letter_reply


class NowRunner:
    """Stands in for the thread pool: runs each task at once."""
    def __init__(self, real):
        self.real = real

    def run(self, fn, on_done, on_failed):
        try:
            result = fn()
        except Exception as e:  # noqa: BLE001 - mirror the real runner's safe messages
            on_failed(str(e))
        else:
            on_done(result)


@pytest.fixture
def engine(tmp_path):
    e = get_engine(f"sqlite:///{(tmp_path / 'v.db').as_posix()}")
    with Session(e) as s, s.begin():
        import_facts_yaml(s, EXAMPLES / "facts.yaml")
        save_profile(s, {"name": {"first": "Alex", "last": "Example"}})
        s.add(Application(company="Example Health", role="Data Analyst",
                          status="Have Not Applied"))
    return e


@pytest.fixture
def view(engine, qtbot, monkeypatch, tmp_path):
    from jobapp import config
    config.set_letters_folder(tmp_path / "pdfs")
    v = letters_view.LettersView(engine)
    qtbot.addWidget(v)
    v.editor.runner = NowRunner(v.runner)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    v.warnings = warnings
    return v


def use_claude(monkeypatch, *replies):
    fake = FakeClaude(*replies)
    monkeypatch.setattr(letters_view, "choose_backend", lambda s: fake)
    return fake


def app_id(engine):
    with Session(engine) as s:
        return s.query(Application).one().id


def test_from_tracker_row_to_pdf(view, engine, monkeypatch, tmp_path):
    fake = use_claude(monkeypatch, angle_reply(), letter_reply())
    view.open_application(app_id(engine))
    ed = view.editor
    assert view.table.rowCount() == 1 and ed.tabs.currentIndex() == 0
    ed.posting.setPlainText(POSTING)
    ed.write_angle_btn.click()
    assert ed.tabs.currentIndex() == 1 and ed.angle_table.rowCount() == 3
    assert "passes" in ed.angle_checks.text()
    ed.write_letter_btn.click()
    assert ed.tabs.currentIndex() == 2 and ed.version.count() == 1
    assert ed.report.fails == [] and "posting term not used" in ed.checks.text()
    assert len(fake.calls) == 2
    ed.approve_btn.click()
    assert view.warnings == []
    assert (tmp_path / "pdfs" / "Example Health Cover Letter - Alex Example.pdf").exists()
    assert ed.approved_label.text() == "✓ Approved"


def test_typing_rechecks_and_saving_makes_a_version(view, engine, monkeypatch):
    use_claude(monkeypatch, angle_reply(), letter_reply())
    view.open_application(app_id(engine))
    ed = view.editor
    ed.posting.setPlainText(POSTING)
    ed.write_angle_btn.click()
    ed.write_letter_btn.click()
    ed.body.setPlainText(ed.body.toPlainText() + "\n\nI am passionate about it.")
    ed._recheck()
    assert "passionate" in ed.checks.text() and ed.save_edit_btn.isEnabled()
    ed.approve_btn.click()  # blocked: a check fails
    assert view.warnings and "Fix the problems" in view.warnings[-1]
    with Session(engine) as s:
        assert s.query(CoverLetter).count() == 2  # the edit was kept as v2
        assert not any(v.approved for v in s.query(CoverLetter))


def test_angle_edit_offers_rewrite(view, engine, monkeypatch):
    fake = use_claude(monkeypatch, angle_reply(), letter_reply(), letter_reply())
    view.open_application(app_id(engine))
    ed = view.editor
    ed.posting.setPlainText(POSTING)
    ed.write_angle_btn.click()
    ed.write_letter_btn.click()
    ed.corrections.setPlainText("Open with the forecasting story")
    assert ed.write_letter_btn.text() == "Save and rewrite letter"
    ed.write_letter_btn.click()
    assert ed.version.count() == 2
    assert "Open with the forecasting story" in fake.calls[-1]["prompt"]


def test_revise_sends_note_and_answers(view, engine, monkeypatch):
    reply = letter_reply(questions=["How many analysts did you train?"])
    fake = use_claude(monkeypatch, angle_reply(), reply, letter_reply())
    view.open_application(app_id(engine))
    ed = view.editor
    ed.posting.setPlainText(POSTING)
    ed.write_angle_btn.click()
    ed.write_letter_btn.click()
    assert len(ed.answers) == 1
    ed.answers[0][1].setText("Six")
    ed.note.setPlainText("Shorter close")
    ed.revise_btn.click()
    sent = fake.calls[-1]["prompt"]
    assert "Shorter close" in sent and "A: Six" in sent and "<draft>" in sent


def test_answer_becomes_a_fact_only_after_the_dialog(view, engine, monkeypatch):
    reply = letter_reply(questions=["How many analysts did you train?"])
    use_claude(monkeypatch, angle_reply(), reply)
    view.open_application(app_id(engine))
    ed = view.editor
    ed.posting.setPlainText(POSTING)
    ed.write_angle_btn.click()
    ed.write_letter_btn.click()
    ed.answers[0][1].setText("Trained 6 new analysts")
    monkeypatch.setattr(letters_view.AnswerToFactDialog, "exec", lambda self: 0)
    ed._answer_to_fact(*ed.answers[0])  # dialog cancelled: nothing saved
    with Session(engine) as s:
        before = len(get_facts(s))
    monkeypatch.setattr(letters_view.AnswerToFactDialog, "exec", lambda self: 1)
    ed._answer_to_fact(*ed.answers[0])
    with Session(engine) as s:
        facts = get_facts(s)
    assert len(facts) == before + 1
    assert any(f.text == "Trained 6 new analysts" and f.status == "ok" for f in facts.values())


def test_no_claude_shows_how_to_add_a_key(view, engine, monkeypatch):
    from jobapp.letters.claude import ClaudeUnavailable

    def none(s):
        raise ClaudeUnavailable("Cover letters need Claude. Add your own API key in Settings.")
    monkeypatch.setattr(letters_view, "choose_backend", none)
    view.open_application(app_id(engine))
    view.editor.posting.setPlainText(POSTING)
    view.editor.write_angle_btn.click()
    assert "API key" in view.warnings[-1]


def test_new_letter_without_a_tracker_job(view, engine, monkeypatch):
    monkeypatch.setattr(letters_view.NewLetterDialog, "exec", lambda self: (
        self.company.setText("Sample Co"), self.role.setText("Analyst"), self._create(), 1)[-1])
    view.new_letter()
    assert view.table.rowCount() == 1 and view.table.item(0, 0).text() == "Sample Co"
    assert "Sample Co" in view.editor.title.text()


def test_fetch_failure_is_shown(view, engine):
    view.open_application(app_id(engine))
    view.editor.link.setText("https://www.linkedin.com/jobs/view/1")
    view.editor.fetch.click()
    assert "LinkedIn" in view.warnings[-1]
