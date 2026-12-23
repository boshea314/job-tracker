"""The Forms page, headless, with fills faked. Only the button records a submission."""

import pytest
from PySide6.QtWidgets import QMessageBox
from sqlalchemy.orm import Session

from jobapp.db import get_engine
from jobapp.desktop import forms_view
from jobapp.forms import service
from jobapp.forms.page import FieldResult, FillResult
from jobapp.models import Application, FormRun
from jobapp.tracker import add_application


class NowRunner:
    def run(self, fn, on_done, on_failed):
        try:
            result = fn()
        except Exception as e:  # noqa: BLE001
            on_failed(str(e))
        else:
            on_done(result)


@pytest.fixture
def engine(tmp_path):
    return get_engine(f"sqlite:///{(tmp_path / 'v.db').as_posix()}")


@pytest.fixture
def view(engine, qtbot, monkeypatch):
    def fake_fill(engine_, application_id=None, queue_item_id=None):
        with Session(engine_) as s, s.begin():
            target = service.target_for(s, application_id, queue_item_id)
            result = FillResult("Greenhouse", "https://example.test/form", "Filled - review",
                                reasons=["Some required questions are left for you."],
                                fields=[FieldResult("First Name*", "text", True, "filled",
                                                    "Alex", "profile: first name"),
                                        FieldResult("Why us?", "textarea", True, "flagged",
                                                    note="a free-text answer")])
            return service.save_run(s, target, result).id
    monkeypatch.setattr(service, "fill", fake_fill)
    v = forms_view.FormsView(engine)
    qtbot.addWidget(v)
    v.runner = NowRunner()
    v.answers = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: v.answers.pop(0))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    return v


def add_app(engine):
    with Session(engine) as s, s.begin():
        return add_application(s, company="Example Health", role="Analyst",
                               status="Have Not Applied",
                               link="https://job-boards.greenhouse.io/example/jobs/1").id


def test_fill_from_tracker_shows_review_and_waits_for_the_user(view, engine):
    app_id = add_app(engine)
    view.fill_application(app_id)
    r = view.review
    assert r.table.rowCount() == 2
    assert r.table.item(0, 0).text().startswith("Why us?")   # things for you come first
    assert "Filled - review" in r.summary.text()
    assert view.table.rowCount() == 1 and r.submit_btn.isEnabled()
    with Session(engine) as s:
        assert s.get(Application, app_id).status == "Have Not Applied"
    view.answers.append(QMessageBox.StandardButton.No)
    r.submit_btn.click()
    with Session(engine) as s:
        assert s.get(Application, app_id).status == "Have Not Applied"   # said no: unchanged
    view.answers.append(QMessageBox.StandardButton.Yes)
    r.submit_btn.click()
    with Session(engine) as s:
        assert s.get(Application, app_id).status == "Submitted - Pending Response"
        assert s.query(FormRun).one().submitted_at is not None
    assert not r.submit_btn.isEnabled() and view.table.rowCount() == 0


def test_add_to_queue_fill_and_skip(view, engine, monkeypatch):
    monkeypatch.setattr(forms_view.AddToQueueDialog, "exec", lambda self: (
        self.link.setText("https://jobs.lever.co/example/0f6c1d2e-1111-2222-3333-444455556666"),
        self.company.setText("Example Freight"), self.role.setText("Ops Analyst"),
        self._add(), 1)[-1])
    view._add()
    assert view.table.rowCount() == 1 and view.review.kind == "queue"
    assert not view.review.submit_btn.isEnabled()   # nothing filled yet
    view.review.fill_btn.click()
    assert view.review.submit_btn.isEnabled()
    view.review.skip_btn.click()
    assert view.table.rowCount() == 0
    with Session(engine) as s:
        assert s.query(Application).count() == 0   # skipping never creates a tracker row


def test_colored_rows_use_dark_text(view, engine):
    from jobapp.desktop.theme import ON_FILL
    view.fill_application(add_app(engine))
    item = view.review.table.item(0, 3)   # the flagged row
    assert item.background().color().name() == "#fff1d6"
    assert item.foreground().color() == ON_FILL


def test_tones_follow_the_theme(qtbot, monkeypatch):
    from jobapp.desktop import theme
    monkeypatch.setattr(theme, "is_dark", lambda: True)
    assert theme.tone("warn") == theme.TONES["warn"][1]
    monkeypatch.setattr(theme, "is_dark", lambda: False)
    assert theme.tone("warn") == theme.TONES["warn"][0]


def test_page_can_be_shown(view):
    view.show()   # the "Show" filter once hid QWidget.show
    assert view.isVisible()


def test_searches_tab_saves_and_google_menu_lists_them(qtbot, engine):
    from jobapp.desktop.searches_view import SearchesTab
    from jobapp.search.searches import get_searches
    tab = SearchesTab(engine)
    qtbot.addWidget(tab)
    tab._add()
    tab.name.setText("Made-up search")
    tab.titles.setPlainText("Data Analyst\nBI Analyst")
    tab.places.setPlainText("Remote")
    from unittest.mock import patch
    with patch("jobapp.desktop.searches_view.QMessageBox"):
        tab._save()
    with Session(engine) as s:
        saved = get_searches(s)
    assert [(x.name, x.titles, x.places) for x in saved] == [
        ("Made-up search", ["Data Analyst", "BI Analyst"], ["Remote"])]
    view = forms_view.FormsView(engine)
    qtbot.addWidget(view)
    view._google_menu()
    assert [a.text() for a in view.google_btn.menu().actions()] == [
        "Open “Made-up search” in your browser"]
    assert "No search yet" in view.last_search.text()
