"""The Forms page: jobs to fill on the left, the chosen job's last fill on the right.

The app fills; the user reviews in Chrome and submits there. "I submitted this" is the
only thing that records an application as submitted (rule 3).
"""

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp.forms import service
from jobapp.tracker import find_duplicates

from .tasks import Runner
from .theme import ON_FILL, tone

STATUS_LOOK = {  # status -> (shown as, background)
    "filled": ("✓ Filled", "#e3f3e6"), "check": ("✗ Check", "#fbe3e3"),
    "flagged": ("⚑ For you", "#fff1d6"), "blank": ("Blank", None),
}


class AddToQueueDialog(QDialog):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add a job to fill")
        self.engine = engine
        self.link, self.company, self.role = QLineEdit(), QLineEdit(), QLineEdit()
        self.link.setPlaceholderText("https://…")
        self.warning = QLabel()
        self.warning.setStyleSheet(f"color:{tone('error')}")
        self.warning.setWordWrap(True)
        self.link.editingFinished.connect(self._check)
        form = QFormLayout(self)
        form.addRow("Job link", self.link)
        form.addRow("Company", self.company)
        form.addRow("Role", self.role)
        form.addRow(self.warning)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._add)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.item_id: int | None = None

    def _check(self) -> None:
        with Session(self.engine) as s:
            dupes = find_duplicates(s, self.link.text(), self.company.text(), self.role.text())
            self.warning.setText("" if not dupes else "Already in the tracker: " + "; ".join(
                f"{d.app.company} — {d.app.role or ''} ({d.app.status})" for d in dupes[:3]))

    def _add(self) -> None:
        try:
            with Session(self.engine) as s, s.begin():
                self.item_id = service.add_to_queue(s, self.link.text(), self.company.text(),
                                                    self.role.text()).id
        except ValueError as e:
            QMessageBox.warning(self, "Not added", str(e))
            return
        self.accept()


class ReviewPanel(QWidget):
    """The last fill of one job: every field, its value and where it came from."""
    fill_requested = Signal()
    submitted = Signal()
    open_letter = Signal(int)
    changed = Signal()

    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.kind: str | None = None
        self.item_id: int | None = None
        self.run_id: int | None = None
        self.letter_id: int | None = None
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Question", "Answer", "From", "Status"])
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(2, 220)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        self.fill_btn = QPushButton("Fill application")
        self.fill_btn.clicked.connect(self.fill_requested)
        self.letter_btn = QPushButton("Open cover letter")
        self.letter_btn.clicked.connect(lambda: self.open_letter.emit(self.letter_id))
        self.skip_btn = QPushButton("Skip this job")
        self.skip_btn.clicked.connect(self._skip)
        self.submit_btn = QPushButton("I submitted this")
        self.submit_btn.setToolTip("Click after you submit the application yourself in Chrome. "
                                   "This records it in the tracker.")
        self.submit_btn.clicked.connect(self._submitted)
        buttons = QHBoxLayout()
        for b in (self.fill_btn, self.letter_btn, self.skip_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.submit_btn)
        note = QLabel("Job Tracker fills the form and leaves it open in Chrome. Check every "
                      "answer there and submit it yourself; the app never submits.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{tone('muted')}")
        v = QVBoxLayout(self)
        v.addWidget(self.title)
        v.addWidget(self.summary)
        v.addWidget(self.table, 1)
        v.addWidget(note)
        v.addLayout(buttons)

    def show_job(self, kind: str, item_id: int) -> None:
        self.kind, self.item_id = kind, item_id
        with Session(self.engine) as s:
            target = service.target_for(s, *((item_id, None) if kind == "tracker"
                                             else (None, item_id)))
            run = service.latest_run(s, *((item_id, None) if kind == "tracker"
                                          else (None, item_id)))
            self.run_id = run.id if run else None
            self.letter_id = (run.letter_id if run and run.letter_id else target.letter_id)
            submitted = bool(run and run.submitted_at)
            data = service.run_result(run) if run else {}
            outcome = run.outcome if run else ""
        role = f" · {escape(target.job.role)}" if target.job.role else ""
        self.title.setText(f"<b style='font-size:15px'>{escape(target.job.company)}</b>{role}")
        self._show(data, outcome, submitted)
        self.skip_btn.setVisible(kind == "queue")
        self.letter_btn.setEnabled(self.letter_id is not None)
        self.submit_btn.setEnabled(run is not None and not submitted
                                   and outcome != "Not filled")
        self.fill_btn.setText("Fill again" if run else "Fill application")

    def _show(self, data: dict, outcome: str, submitted: bool) -> None:
        fields = data.get("fields", [])
        counts = {k: sum(f["status"] == k for f in fields) for k in STATUS_LOOK}
        parts = []
        if not outcome:
            parts.append("Not filled yet.")
        else:
            parts.append(f"<b>{escape(outcome)}</b>" + (" · submitted" if submitted else ""))
            if fields:
                parts.append(f"{counts['filled']} filled, {counts['flagged']} for you, "
                             f"{counts['check']} to check, {counts['blank']} blank")
        reasons = data.get("reasons", [])
        if data.get("letter_draft"):
            reasons = ["The cover letter is a draft written for this form: review it before "
                       "you submit."] + reasons
        if data.get("blocked"):
            reasons.append(f"{len(data['blocked'])} submit attempt(s) by the page were blocked.")
        html = " · ".join(parts)
        if reasons:
            html += "<ul style='margin:4px 0'>" + "".join(
                f"<li style='color:{tone('warn')}'>{escape(r)}</li>" for r in reasons) + "</ul>"
        self.summary.setText(html)
        self.table.setRowCount(0)
        order = {"flagged": 0, "check": 1, "filled": 2, "blank": 3}
        for f in sorted(fields, key=lambda f: (order.get(f["status"], 4), not f["required"])):
            i = self.table.rowCount()
            self.table.insertRow(i)
            shown, color = STATUS_LOOK.get(f["status"], (f["status"], None))
            if f.get("note"):
                shown += f" — {f['note']}"
            label = f["label"] or "(unlabelled field)"
            for c, text in enumerate((label + (" *" if f["required"] and "*" not in label
                                               else ""), f.get("value", ""),
                                      f.get("source", ""), shown)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if color:
                    item.setBackground(QColor(color))
                    item.setForeground(ON_FILL)
                self.table.setItem(i, c, item)
        self.table.resizeRowsToContents()

    def _skip(self) -> None:
        with Session(self.engine) as s, s.begin():
            service.skip(s, self.item_id)
        self.changed.emit()

    def _submitted(self) -> None:
        sure = QMessageBox.question(
            self, "I submitted this",
            "Did you submit this application yourself in Chrome? It will be recorded in the "
            "tracker as submitted today.")
        if sure != QMessageBox.StandardButton.Yes:
            return
        with Session(self.engine) as s, s.begin():
            app = service.mark_submitted(s, self.run_id)
            app_id = app.id
        self.kind, self.item_id = "tracker", app_id
        self.show_job("tracker", app_id)
        self.submitted.emit()
        self.changed.emit()


class FormsView(QWidget):
    open_letter = Signal(int)
    tracker_changed = Signal()

    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.runner = Runner(self)
        self.show_filter = QComboBox()
        self.show_filter.addItems(["To do", "All"])
        self.show_filter.currentIndexChanged.connect(self.refresh)
        add = QPushButton("Add job to fill…")
        add.clicked.connect(self._add)
        top = QHBoxLayout()
        top.addWidget(QLabel("Show"))
        top.addWidget(self.show_filter)
        top.addStretch(1)
        top.addWidget(add)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Company", "Role", "Site", "Status", "Last fill"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._chosen)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addLayout(top)
        lv.addWidget(self.table, 1)

        self.review = ReviewPanel(engine)
        self.review.fill_requested.connect(self._fill_current)
        self.review.open_letter.connect(self.open_letter)
        self.review.changed.connect(self.refresh)
        self.review.submitted.connect(self.tracker_changed)
        self.status = QLabel()
        self.status.setStyleSheet(f"color:{tone('muted')}")
        empty = QLabel("Choose a job, add one with Add job to fill, or right-click a job in the "
                       "Tracker and choose Fill application.")
        empty.setWordWrap(True)
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.right = QStackedWidget()
        self.right.addWidget(empty)
        self.right.addWidget(self.review)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.right, 1)
        rv.addWidget(self.status)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([520, 900])
        layout = QVBoxLayout(self)
        layout.addWidget(split)
        self.runner.busy_changed.connect(self._busy)
        self.refresh()

    def refresh(self) -> None:
        keep = (self.review.kind, self.review.item_id)
        with Session(self.engine) as s:
            rows = service.rows(s, show_all=self.show_filter.currentText() == "All")
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r in rows:
            i = self.table.rowCount()
            self.table.insertRow(i)
            for c, text in enumerate((r.company, r.role, r.site, r.status, r.last_fill)):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, (r.kind, r.id))
                self.table.setItem(i, c, item)
            if (r.kind, r.id) == keep:
                self.table.selectRow(i)
        self.table.blockSignals(False)
        if keep[1] is not None:
            self.review.show_job(*keep)

    def _chosen(self) -> None:
        items = self.table.selectedItems()
        if items:
            self.open_job(*items[0].data(Qt.ItemDataRole.UserRole))

    def open_job(self, kind: str, item_id: int) -> None:
        self.review.show_job(kind, item_id)
        self.right.setCurrentWidget(self.review)

    def fill_application(self, app_id: int) -> None:
        """From a tracker row: show the job here and fill it."""
        self.open_job("tracker", app_id)
        self._fill_current()

    def _fill_current(self) -> None:
        kind, item_id = self.review.kind, self.review.item_id
        if item_id is None:
            return
        args = {"application_id": item_id} if kind == "tracker" else {"queue_item_id": item_id}
        self.status.setText("Filling in Chrome… (a cover letter can take a minute)")
        self.runner.run(lambda: service.fill(self.engine, **args),
                        lambda run_id: self._filled(kind, item_id), self._failed)

    def _filled(self, kind: str, item_id: int) -> None:
        self.status.setText("Filled. Review it in Chrome, then submit it there yourself.")
        self.refresh()
        self.open_job(kind, item_id)

    def _failed(self, message: str) -> None:
        self.status.setText("")
        QMessageBox.warning(self, "Form filling", message)

    def _busy(self, busy: bool) -> None:
        self.review.fill_btn.setEnabled(not busy)

    def _add(self) -> None:
        dialog = AddToQueueDialog(self.engine, self)
        if dialog.exec() and dialog.item_id:
            self.show_filter.setCurrentText("To do")
            self.refresh()
            self.open_job("queue", dialog.item_id)
