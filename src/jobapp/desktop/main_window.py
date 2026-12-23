"""The main window: page list on the left, the page on the right, actions on top."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QLabel, QListWidget, QListWidgetItem, QMainWindow, QSplitter,
                               QStackedWidget, QToolBar)
from sqlalchemy.engine import Engine

from jobapp.config import ConnectionSettings

from .add_job_dialog import AddJobDialog
from .import_dialog import ImportDialog
from .insights_view import InsightsView
from .forms_view import FormsView
from .letters_view import LettersView
from .settings_view import SettingsView
from .tracker_model import TrackerModel
from .tracker_view import TrackerView

PAGES = ["Tracker", "Insights", "Letters", "Forms", "Settings"]
LATER: dict[str, str] = {}


class MainWindow(QMainWindow):
    change_database = Signal()

    def __init__(self, engine: Engine, settings: ConnectionSettings | None, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.setWindowTitle("Job Tracker")
        self.resize(1400, 860)

        self.model = TrackerModel(engine)
        self.tracker = TrackerView(self.model)
        self.insights = InsightsView(engine)
        self.letters = LettersView(engine)
        self.tracker.write_letter.connect(self.write_letter)
        self.forms = FormsView(engine)
        self.tracker.fill_application.connect(self.fill_application)
        self.forms.open_letter.connect(self.open_letter)
        self.forms.tracker_changed.connect(self.tracker_reload)
        self.forms.start_daily()     # the automatic once-a-day search
        self.settings = SettingsView(engine, settings)
        self.settings.change_database.connect(self.change_database)
        self._insights_stale = False
        self.model.changed.connect(self._mark_stale)
        self.model.modelReset.connect(self._mark_stale)

        self.stack = QStackedWidget()
        for page in (self.tracker, self.insights, self.letters, self.forms, self.settings):
            if isinstance(page, QLabel):
                page.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.stack.addWidget(page)
        self.nav = QListWidget()
        for name in PAGES:
            item = QListWidgetItem(name)
            if name in LATER:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip(LATER[name])
            self.nav.addItem(item)
        self.nav.setMaximumWidth(170)
        self.nav.currentRowChanged.connect(self._show_page)
        split = QSplitter()
        split.addWidget(self.nav)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)

        bar = QToolBar("Actions")
        bar.setMovable(False)
        self.addToolBar(bar)
        for text, slot in (("Add job", self.add_job), ("Import CSV", self.import_csv),
                           ("Refresh", self.refresh)):
            act = QAction(text, self)
            act.triggered.connect(slot)
            bar.addAction(act)
        label = settings.label() if settings else "DATABASE_URL"
        self.statusBar().addPermanentWidget(QLabel(f"● Connected: {label}"))
        self.nav.setCurrentRow(0)

    def _mark_stale(self) -> None:
        self._insights_stale = True

    def _show_page(self, row: int) -> None:
        if PAGES[row] == "Insights" and self._insights_stale:
            self.insights.refresh()
            self._insights_stale = False
        self.stack.setCurrentIndex(row)

    def refresh(self) -> None:
        self.tracker.reload()
        self.insights.refresh()
        self._insights_stale = False

    def add_job(self) -> None:
        if AddJobDialog(self.engine, self).exec():
            self.statusBar().showMessage("Job added.", 4000)
            self.refresh()

    def import_csv(self) -> None:
        dialog = ImportDialog(self.engine, self)
        dialog.exec()
        if dialog.imported:
            self.refresh()

    def write_letter(self, app_id: int) -> None:
        """From a tracker row: open (or start) that job's cover letter."""
        self.letters.open_application(app_id)
        self.nav.setCurrentRow(PAGES.index("Letters"))

    def fill_application(self, app_id: int) -> None:
        """From a tracker row: fill that job's application form in Chrome."""
        self.nav.setCurrentRow(PAGES.index("Forms"))
        self.forms.fill_application(app_id)

    def open_letter(self, letter_id: int) -> None:
        self.letters.open_letter(letter_id)
        self.nav.setCurrentRow(PAGES.index("Letters"))

    def tracker_reload(self) -> None:
        self.model.reload()

