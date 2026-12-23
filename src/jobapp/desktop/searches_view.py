"""Settings > Searches: the user's saved searches, the daily run, pre-fill and hiring.cafe."""

from PySide6.QtWidgets import (QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp.search import searches as store
from jobapp.search.boards import watchlist
from jobapp.search.searches import Options, Search

from .tasks import Runner
from .theme import tone


def _lines(box: QPlainTextEdit) -> list[str]:
    return [l.strip() for l in box.toPlainText().splitlines() if l.strip()]


class SearchesTab(QWidget):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.runner = Runner(self)
        with Session(engine) as s:
            self.searches = store.get_searches(s)
            options = store.get_options(s)
            boards = len(watchlist(s))

        # --- the searches
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show)
        add, remove = QPushButton("Add search"), QPushButton("Remove")
        add.clicked.connect(self._add)
        remove.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(remove)
        left = QVBoxLayout()
        left.addWidget(self.list, 1)
        left.addLayout(buttons)
        self.name = QLineEdit()
        self.titles, self.places, self.exclude = (QPlainTextEdit() for _ in range(3))
        self.days = QSpinBox()
        self.days.setRange(1, 30)
        for w in (self.name, self.titles, self.places, self.exclude):
            (w.textChanged).connect(self._edited)
        self.days.valueChanged.connect(self._edited)
        editor = QFormLayout()
        editor.addRow("Name", self.name)
        editor.addRow("Titles (one per line)", self.titles)
        editor.addRow("Places (one per line; 'Remote' for remote jobs)", self.places)
        editor.addRow("Leave out titles with (one per line)", self.exclude)
        editor.addRow("Days back", self.days)
        save = QPushButton("Save searches")
        save.clicked.connect(self._save)
        right = QVBoxLayout()
        right.addLayout(editor)
        right.addWidget(save)
        top = QHBoxLayout()
        top.addLayout(left, 1)
        top.addLayout(right, 3)
        group = QGroupBox("Searches")
        group.setLayout(top)

        # --- running
        self.daily = QCheckBox("Search once a day while Job Tracker is open (first time after "
                               "3 AM)")
        self.daily.setChecked(options.daily)
        self.prefill = QCheckBox("Fill new jobs' forms straight away, each in its own Chrome tab")
        self.prefill.setChecked(options.prefill)
        self.limit = QSpinBox()
        self.limit.setRange(0, 50)
        self.limit.setValue(options.prefill_limit)
        for w in (self.daily, self.prefill):
            w.toggled.connect(self._save_options)
        self.limit.valueChanged.connect(self._save_options)
        running = QFormLayout()
        running.addRow(self.daily)
        running.addRow(self.prefill)
        running.addRow("Fill at most this many a run", self.limit)
        note = QLabel(f"Watching {boards} company boards on Greenhouse, Lever and Ashby: every "
                      "board in your tracker and queue, plus boards from pasted links.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{tone('muted')}")
        running.addRow(note)
        run_group = QGroupBox("Running")
        run_group.setLayout(running)

        # --- hiring.cafe
        self.feed = QLineEdit(options.hiringcafe_feed)
        self.feed.setPlaceholderText("https://hiringcafe.com/saved?feed=…")
        self.feed.editingFinished.connect(self._save_options)
        sign_in = QPushButton("Sign in to hiring.cafe…")
        sign_in.clicked.connect(self._sign_in)
        hc = QFormLayout()
        hc.addRow("Saved feed link", self.feed)
        hc.addRow("", sign_in)
        hc_note = QLabel("Sign in yourself in the Chrome window that opens. It's kept only for "
                         "hiring.cafe, apart from the one that fills forms. Job Tracker never "
                         "types your password; it reuses your sign-in to read the feed.")
        hc_note.setWordWrap(True)
        hc_note.setStyleSheet(f"color:{tone('muted')}")
        hc.addRow(hc_note)
        hc_group = QGroupBox("hiring.cafe")
        hc_group.setLayout(hc)

        layout = QVBoxLayout(self)
        layout.addWidget(group, 3)
        layout.addWidget(run_group)
        layout.addWidget(hc_group)
        self._loading = False
        self._fill_list()

    # ----- searches
    def _fill_list(self, row: int = 0) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([s.name for s in self.searches])
        self.list.blockSignals(False)
        if self.searches:
            self.list.setCurrentRow(min(row, len(self.searches) - 1))
        self._show(self.list.currentRow())

    def _show(self, row: int) -> None:
        self._loading = True
        s = self.searches[row] if 0 <= row < len(self.searches) else None
        for w in (self.name, self.titles, self.places, self.exclude, self.days):
            w.setEnabled(s is not None)
        self.name.setText(s.name if s else "")
        self.titles.setPlainText("\n".join(s.titles) if s else "")
        self.places.setPlainText("\n".join(s.places) if s else "")
        self.exclude.setPlainText("\n".join(s.exclude) if s else "")
        self.days.setValue(s.days if s else 3)
        self._loading = False

    def _edited(self) -> None:
        row = self.list.currentRow()
        if self._loading or not 0 <= row < len(self.searches):
            return
        self.searches[row] = Search(self.name.text(), _lines(self.titles), _lines(self.places),
                                    _lines(self.exclude), self.days.value())
        self.list.item(row).setText(self.name.text())

    def _add(self) -> None:
        self.searches.append(Search(f"Search {len(self.searches) + 1}",
                                    exclude=["intern", "internship", "director", "principal"]))
        self._fill_list(len(self.searches) - 1)

    def _remove(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.searches):
            del self.searches[row]
            self._fill_list(row)

    def _save(self) -> None:
        try:
            with Session(self.engine) as s, s.begin():
                store.save_searches(s, self.searches)
        except ValueError as e:
            QMessageBox.warning(self, "Searches", str(e))
            return
        QMessageBox.information(self, "Searches", "Searches saved.")

    # ----- options
    def _save_options(self) -> None:
        options = Options(self.daily.isChecked(), self.prefill.isChecked(), self.limit.value(),
                          self.feed.text())
        try:
            with Session(self.engine) as s, s.begin():
                store.save_options(s, options)
        except ValueError as e:
            QMessageBox.warning(self, "Searches", str(e))

    def _sign_in(self) -> None:
        from jobapp.search.hiringcafe import open_sign_in
        self.runner.run(open_sign_in, lambda _: None,
                        lambda m: QMessageBox.warning(self, "hiring.cafe", m))
