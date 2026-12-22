"""The desktop windows, run headless. Logic is tested in the core; these check the wiring."""


import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from sqlalchemy.orm import Session

from jobapp import config, keychain
from jobapp.colors import STATUS_COLORS
from jobapp.db import get_engine
from jobapp.importer import import_tracker
from jobapp.models import Application, StatusHistory

from test_dashboard import ROWS, TODAY, path_for


@pytest.fixture
def engine(tmp_path):
    e = get_engine(f"sqlite:///{(tmp_path / 'd.db').as_posix()}")
    import_tracker(e, path_for(tmp_path, ROWS))
    return e


@pytest.fixture
def model(engine, qtbot):
    from jobapp.desktop.tracker_model import TrackerModel
    return TrackerModel(engine, today=TODAY)


def cell(model, company, field):
    from jobapp.desktop.tracker_model import FIELDS
    row = list(model.view["company"]).index(company)
    return model.index(row, FIELDS.index(field))


def test_grid_shows_every_row_in_sheet_order(model):
    from jobapp.desktop.tracker_model import COLUMNS
    assert model.rowCount() == len(ROWS)
    assert [model.headerData(i, Qt.Orientation.Horizontal) for i in range(9)] == [
        "Company", "Application Status", "Role", "Low Salary", "High Salary", "Date Submitted",
        "Link to Job Req", "Rejection Reason", "Notes/Contact"]
    assert len(COLUMNS) == 12


def test_status_cells_use_the_sheet_colors(model):
    idx = cell(model, "Beta", "status")
    bg = model.data(idx, Qt.ItemDataRole.BackgroundRole).color()
    assert bg == QColor(STATUS_COLORS["Ghosted"][0])


def test_stale_rows_are_shaded_and_bold(model):
    assert model.data(cell(model, "Beta", "days"), Qt.ItemDataRole.FontRole).bold()
    assert model.data(cell(model, "Acme", "days"), Qt.ItemDataRole.FontRole) is None
    assert model.stale_count() == 2  # Beta (ghosted, 50 days), Fox (follow-up, 36 days)


def test_edit_saves_and_survives_restart(model, engine, tmp_path):
    from jobapp.desktop.tracker_model import TrackerModel
    assert model.setData(cell(model, "Acme", "status"), "Interviewing")
    assert model.setData(cell(model, "Acme", "low_salary"), "$105,000")
    assert model.setData(cell(model, "Acme", "date_submitted"), "12/01/2026")
    assert model.data(cell(model, "Acme", "low_salary")) == "$105,000"
    engine.dispose()
    fresh = TrackerModel(get_engine(f"sqlite:///{(tmp_path / 'd.db').as_posix()}"), today=TODAY)
    idx = cell(fresh, "Acme", "status")
    assert fresh.data(idx) == "Interviewing"
    assert fresh.data(cell(fresh, "Acme", "date_submitted")) == "12/01/2026"
    with Session(fresh.engine) as s:
        acme = s.query(Application).filter_by(company="Acme").one()
        changes = s.query(StatusHistory).filter_by(application_id=acme.id).all()
        assert [(h.old_status, h.new_status) for h in changes] == [
            (None, "Submitted - Pending Response"), ("Submitted - Pending Response", "Interviewing")]


def test_bad_edit_is_refused_with_a_message(model, qtbot):
    with qtbot.waitSignal(model.error) as sig:
        assert not model.setData(cell(model, "Acme", "status"), "Hired!")
    assert "statuses" in sig.args[0]
    assert model.data(cell(model, "Acme", "status")) == "Submitted - Pending Response"


def test_read_only_columns(model):
    assert not model.flags(cell(model, "Acme", "board")) & Qt.ItemFlag.ItemIsEditable
    assert model.flags(cell(model, "Acme", "notes")) & Qt.ItemFlag.ItemIsEditable


def test_filters_and_sorting(model, qtbot):
    from jobapp.desktop.tracker_view import TrackerView
    view = TrackerView(model)
    qtbot.addWidget(view)
    view.filters.search.setText("acme")
    assert model.rowCount() == 1 and "1 of 8 shown" in view.count.text()
    view.filters.search.clear()
    from jobapp.desktop.tracker_model import FIELDS
    view.table.sortByColumn(FIELDS.index("company"), Qt.SortOrder.AscendingOrder)
    first = view.proxy.index(0, FIELDS.index("company")).data()
    assert first == "Acme"
    view.table.sortByColumn(FIELDS.index("date_submitted"), Qt.SortOrder.AscendingOrder)
    last = view.proxy.index(view.proxy.rowCount() - 1, FIELDS.index("company")).data()
    assert last == "Hotel"  # no date sorts last
    view.table.sortByColumn(FIELDS.index("date_submitted"), Qt.SortOrder.DescendingOrder)
    last = view.proxy.index(view.proxy.rowCount() - 1, FIELDS.index("company")).data()
    assert last == "Hotel"  # still last when sorted newest first


def test_only_web_links_open():
    from jobapp.desktop.tracker_view import open_web_link
    assert not open_web_link("file:///etc/passwd")
    assert not open_web_link("javascript:alert(1)")


def test_main_window_pages(engine, qtbot):
    from jobapp.desktop.main_window import PAGES, MainWindow
    win = MainWindow(engine, config.ConnectionSettings(sqlite_path="d.db"))
    qtbot.addWidget(win)
    assert [win.nav.item(i).text() for i in range(win.nav.count())] == PAGES
    letters = win.nav.item(PAGES.index("Letters"))
    assert not letters.flags() & Qt.ItemFlag.ItemIsEnabled
    win.nav.setCurrentRow(PAGES.index("Insights"))
    assert win.stack.currentWidget() is win.insights


def test_insights_totals_match(engine, qtbot):
    from jobapp.desktop.insights_view import InsightsView
    view = InsightsView(engine)
    qtbot.addWidget(view)
    view.refresh(TODAY)
    assert (view.tiles.applied, view.tiles.responses, view.tiles.awaiting) == (8, 3, 3)


def test_add_job_dialog_values(engine, qtbot):
    from jobapp.desktop.add_job_dialog import AddJobDialog
    d = AddJobDialog(engine)
    qtbot.addWidget(d)
    d.company.setText("Zulu")
    d.status.setCurrentIndex(d.status.findData("Have Not Applied"))
    v = d.values()
    assert v["company"] == "Zulu" and v["status"] == "Have Not Applied"
    assert v["date_submitted"] is None and v["low_salary"] is None


def test_import_dialog_runs_and_refuses_bad_files(engine, tmp_path):
    from jobapp.desktop.import_dialog import ImportError_, run_import, save_template
    report = run_import(engine, path_for(tmp_path, ROWS), None, final=False)
    assert "0 added" in report and "8 unchanged" in report
    template = tmp_path / "template.csv"
    save_template(template)
    with pytest.raises(ImportError_, match="no rows"):
        run_import(engine, template, None, final=False)
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b,c\n1,2,3\n")
    with pytest.raises(ImportError_, match="columns"):
        run_import(engine, bad, None, final=False)


def test_connection_dialog_needs_a_passing_test(qtbot, tmp_path):
    from jobapp.desktop.connection_dialog import ConnectionDialog
    d = ConnectionDialog()
    qtbot.addWidget(d)
    d.path.setText(str(tmp_path / "mine.db"))
    assert not d.connect_button.isEnabled()
    d._test()
    assert d.connect_button.isEnabled() and "empty" in d.status.text()
    d.path.setText(str(tmp_path / "other.db"))
    assert not d.connect_button.isEnabled()  # changed since the test
    d._test()
    d._connect()
    assert config.load().sqlite_path == str(tmp_path / "other.db")


def test_connection_dialog_never_saves_password_to_file(qtbot, isolated):
    from jobapp.desktop.connection_dialog import ConnectionDialog
    d = ConnectionDialog()
    qtbot.addWidget(d)
    d.use_pg.setChecked(True)
    for w, v in ((d.host, "db.example"), (d.database, "jobs"), (d.username, "alex"),
                 (d.password, "hunter2")):
        w.setText(v)
    d.remember.setChecked(True)
    d._tested = d._key()  # skip the network; pretend the test passed
    d._connect()
    assert "hunter2" not in config.CONFIG_FILE.read_text()
    assert keychain.get_db_password(config.load()) == "hunter2"


def test_api_key_tab_saves_to_keychain_and_forgets_the_text(qtbot, isolated):
    from jobapp.desktop.settings_view import ClaudeTab
    tab = ClaudeTab()
    qtbot.addWidget(tab)
    assert "No API key" in tab.state.text()
    tab.key.setText("sk-ant-test-123")
    tab.save()
    assert tab.key.text() == "" and "is saved" in tab.state.text()
    assert "sk-ant" not in tab.state.text()
    assert keychain.get_api_key() == "sk-ant-test-123"
    tab.remove()
    assert keychain.get_api_key() is None


def test_facts_tab_round_trip(engine, qtbot, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from jobapp.desktop.settings_view import FactsTab
    from jobapp.letters.facts import EXAMPLES
    from jobapp.userdata import get_facts, import_facts_yaml
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    with Session(engine) as s, s.begin():
        import_facts_yaml(s, EXAMPLES / "facts.yaml")
    tab = FactsTab(engine)
    qtbot.addWidget(tab)
    assert tab.table.rowCount() == 7
    tab.save()
    with Session(engine) as s:
        assert len(get_facts(s)) == 7
