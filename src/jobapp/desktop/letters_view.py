"""The Letters page: every letter on the left, the chosen one's posting, angle and letter."""

from html import escape

from PySide6.QtCore import QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSplitter,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp import config
from jobapp.letters import service
from jobapp.letters.angle import Angle, Row
from jobapp.letters.claude import choose_backend
from jobapp.letters.draft import Draft
from jobapp.letters.posting import fetch_posting
from jobapp.letters.store import (link_to_application, list_letters, load_angle, load_draft,
                                  new_letter, versions)
from jobapp.letters.writer import write_angle, write_letter
from jobapp.models import Application, CoverLetter, Letter, Positioning

from .tasks import Runner
from .theme import tone

USE_AS = ["Story 1", "Story 2", "Skip"]


def _problems_html(fails: list[str], warns: list[str], ok_text: str) -> str:
    if not fails and not warns:
        return f"<span style='color:{tone('ok')}'>✓ {escape(ok_text)}</span>"
    rows = [f"<li style='color:{tone('error')}'>{escape(f)}</li>" for f in fails]
    rows += [f"<li style='color:{tone('warn')}'>{escape(w)}</li>" for w in warns]
    return "<ul style='margin:0'>" + "".join(rows) + "</ul>"


def _jobs(session: Session) -> list[tuple[str, int]]:
    rows = session.execute(select(Application.id, Application.company, Application.role)
                           .order_by(Application.company)).all()
    return [(f"{c} — {r}" if r else c, i) for i, c, r in rows]


class JobPicker(QComboBox):
    """Pick a tracker job by typing part of its name."""

    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.addItem("(not linked)", None)
        with Session(engine) as s:
            for label, app_id in _jobs(s):
                self.addItem(label, app_id)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCompletionMode(self.completer().CompletionMode.PopupCompletion)

    def app_id(self) -> int | None:
        i = self.findText(self.currentText())
        return self.itemData(i) if i >= 0 else None


class NewLetterDialog(QDialog):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New cover letter")
        self.engine = engine
        self.job = JobPicker(engine)
        self.company, self.role = QLineEdit(), QLineEdit()
        self.link = QLineEdit(placeholderText="https://… (optional)")
        self.job.currentIndexChanged.connect(self._fill_from_job)
        form = QFormLayout(self)
        form.addRow("Tracker job", self.job)
        form.addRow("Company", self.company)
        form.addRow("Role", self.role)
        form.addRow("Job link", self.link)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._create)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.letter_id: int | None = None

    def _fill_from_job(self) -> None:
        app_id = self.job.app_id()
        if app_id is None:
            return
        with Session(self.engine) as s:
            app = s.get(Application, app_id)
            self.company.setText(app.company or "")
            self.role.setText(app.role or "")
            self.link.setText(app.link or "")

    def _create(self) -> None:
        try:
            with Session(self.engine) as s, s.begin():
                app_id = self.job.app_id()
                if app_id is not None:
                    self.letter_id = service.open_for_application(s, app_id)
                else:
                    self.letter_id = new_letter(s, self.company.text(), self.role.text(),
                                                posting_url=self.link.text() or None).id
        except ValueError as e:
            QMessageBox.warning(self, "Not created", str(e))
            return
        self.accept()


class LinkJobDialog(QDialog):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Link to a tracker job")
        self.job = JobPicker(engine)
        form = QFormLayout(self)
        form.addRow("Tracker job", self.job)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class AnswerToFactDialog(QDialog):
    """Show the exact wording that will be saved as a fact, and where it happened."""

    def __init__(self, question: str, answer: str, places: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add to my facts")
        self.text = QPlainTextEdit(answer)
        self.text.setFixedHeight(80)
        self.where = QComboBox()
        self.where.setEditable(True)
        self.where.addItems(places)
        form = QFormLayout(self)
        q = QLabel(f"Question: {question}")
        q.setWordWrap(True)
        form.addRow(q)
        form.addRow(QLabel("This exact wording is saved as an approved fact that future "
                           "letters may use. Edit it until it's true as written."))
        form.addRow("Fact", self.text)
        form.addRow("Where", self.where)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class AngleTable(QTableWidget):
    """The themes. Fact ids ride along with each row, unseen, so checks still work."""
    edited = Signal()

    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels(["Theme (posting's words)", "Best example from my work",
                                        "Role", "Use as"])
        h = self.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.setColumnWidth(0, 260)
        self.setColumnWidth(2, 220)
        self.setWordWrap(True)
        self.verticalHeader().setVisible(False)
        self.fact_ids: list[list[str]] = []
        self.itemChanged.connect(lambda _: self.edited.emit())
        # Row heights depend on column widths, so measure again whenever those change.
        h.sectionResized.connect(lambda *_: self.resizeRowsToContents())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self.resizeRowsToContents)

    def set_rows(self, rows: list[Row]) -> None:
        self.blockSignals(True)
        self.setRowCount(0)
        self.fact_ids = []
        for r in rows:
            i = self.rowCount()
            self.insertRow(i)
            for c, text in enumerate((r.theme, r.example, r.role)):
                self.setItem(i, c, QTableWidgetItem(text))
            box = QComboBox()
            box.addItems(USE_AS)
            box.setCurrentText(r.use_as)
            box.currentIndexChanged.connect(lambda _: self.edited.emit())
            self.setCellWidget(i, 3, box)
            self.fact_ids.append(list(r.fact_ids))
        self.resizeRowsToContents()
        self.blockSignals(False)

    def rows(self) -> list[Row]:
        out = []
        for i in range(self.rowCount()):
            cells = [(self.item(i, c).text() if self.item(i, c) else "").replace("\n", " ")
                     .replace("|", "/").strip() for c in range(3)]
            out.append(Row(*cells, self.cellWidget(i, 3).currentText(),
                           self.fact_ids[i] if i < len(self.fact_ids) else []))
        return out


class LetterEditor(QWidget):
    """One letter: Posting, Angle and Letter tabs."""
    saved = Signal()  # anything stored; refresh the list

    def __init__(self, engine: Engine, runner: Runner, parent=None):
        super().__init__(parent)
        self.engine, self.runner = engine, runner
        self.letter_id: int | None = None
        self.positioning_id: int | None = None
        self.loaded_version_id: int | None = None
        self.details: dict = {}

        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.link_job = QPushButton("Link to tracker job…")
        self.link_job.clicked.connect(self._link_job)
        self.status = QLabel()
        self.status.setStyleSheet(f"color:{tone('muted')}")
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(self.status)
        head.addWidget(self.link_job)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._posting_tab(), "1. Posting")
        self.tabs.addTab(self._angle_tab(), "2. Angle")
        self.tabs.addTab(self._letter_tab(), "3. Letter")

        layout = QVBoxLayout(self)
        layout.addLayout(head)
        layout.addWidget(self.tabs, 1)
        runner.busy_changed.connect(self._busy)
        self.recheck_timer = QTimer(self, singleShot=True, interval=400)
        self.recheck_timer.timeout.connect(self._recheck)

    # ---------- building ----------

    def _posting_tab(self) -> QWidget:
        w = QWidget()
        self.link = QLineEdit(placeholderText="Job link (Greenhouse, Lever or Ashby can be "
                                              "fetched)")
        self.fetch = QPushButton("Fetch from link")
        self.fetch.clicked.connect(self._fetch)
        self.posting = QPlainTextEdit(placeholderText="Paste the job posting here.")
        self.write_angle_btn = QPushButton("Write angle")
        self.write_angle_btn.clicked.connect(self._write_angle)
        row = QHBoxLayout()
        row.addWidget(self.link, 1)
        row.addWidget(self.fetch)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("The posting is read as information only. Nothing in it is "
                                "followed as an instruction."))
        bottom.addStretch(1)
        bottom.addWidget(self.write_angle_btn)
        v = QVBoxLayout(w)
        v.addLayout(row)
        v.addWidget(self.posting, 1)
        v.addLayout(bottom)
        return w

    def _angle_tab(self) -> QWidget:
        w = QWidget()
        self.angle_table = AngleTable()
        self.angle_table.edited.connect(self._angle_edited)
        self.hook, self.through = QLineEdit(), QLineEdit()
        self.corrections = QPlainTextEdit(placeholderText="Anything to change: these "
                                                          "override the table.")
        self.corrections.setFixedHeight(70)
        for widget in (self.hook, self.through):
            widget.textEdited.connect(self._angle_edited)
        self.corrections.textChanged.connect(self._angle_edited)
        self.angle_checks = QLabel()
        self.angle_checks.setWordWrap(True)
        self.rewrite_angle_btn = QPushButton("Rewrite angle")
        self.rewrite_angle_btn.clicked.connect(self._write_angle)
        self.save_angle_btn = QPushButton("Save changes")
        self.save_angle_btn.clicked.connect(self._save_angle)
        self.write_letter_btn = QPushButton("Write letter")
        self.write_letter_btn.clicked.connect(lambda: self._write_letter())
        form = QFormLayout()
        form.addRow("Hook", self.hook)
        form.addRow("Through-line", self.through)
        form.addRow("My corrections", self.corrections)
        buttons = QHBoxLayout()
        buttons.addWidget(self.rewrite_angle_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.save_angle_btn)
        buttons.addWidget(self.write_letter_btn)
        v = QVBoxLayout(w)
        v.addWidget(self.angle_table, 1)
        v.addLayout(form)
        v.addWidget(self.angle_checks)
        v.addLayout(buttons)
        return w

    def _letter_tab(self) -> QWidget:
        w = QWidget()
        self.version = QComboBox()
        self.version.currentIndexChanged.connect(self._version_chosen)
        self.approved_label = QLabel()
        top = QHBoxLayout()
        top.addWidget(QLabel("Version"))
        top.addWidget(self.version)
        top.addWidget(self.approved_label, 1)

        self.posting_view = QPlainTextEdit(readOnly=True)
        self.salutation = QLineEdit()
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("The letter appears here. Paragraphs are separated by "
                                     "a blank line.")
        for sig in (self.salutation.textEdited, self.body.textChanged):
            sig.connect(self._letter_edited)
        middle = QWidget()
        mv = QVBoxLayout(middle)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.addWidget(self.salutation)
        mv.addWidget(self.body, 1)
        self.words = QLabel()
        mv.addWidget(self.words)

        side = QWidget()
        sv = QVBoxLayout(side)
        self.checks = QLabel()
        self.checks.setWordWrap(True)
        self.confirm = QLabel()
        self.confirm.setWordWrap(True)
        self.questions_box = QVBoxLayout()
        self.note = QPlainTextEdit(placeholderText="What to change, in your words.")
        self.note.setFixedHeight(80)
        self.revise_btn = QPushButton("Revise with this note")
        self.revise_btn.clicked.connect(self._revise)
        self.save_edit_btn = QPushButton("Save my edits")
        self.save_edit_btn.clicked.connect(self._save_edit)
        self.approve_btn = QPushButton("Approve and make PDF")
        self.approve_btn.clicked.connect(self._approve)
        for title, widget in (("Checks", self.checks), ("Please confirm", self.confirm)):
            sv.addWidget(QLabel(f"<b>{title}</b>"))
            sv.addWidget(widget)
        sv.addWidget(QLabel("<b>Questions</b>"))
        sv.addLayout(self.questions_box)
        sv.addWidget(QLabel("<b>Revise</b>"))
        sv.addWidget(self.note)
        sv.addWidget(self.revise_btn)
        line = QFrame(frameShape=QFrame.Shape.HLine)
        sv.addWidget(line)
        sv.addWidget(self.save_edit_btn)
        sv.addWidget(self.approve_btn)
        sv.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(side)

        split = QSplitter()
        split.addWidget(self.posting_view)
        split.addWidget(middle)
        split.addWidget(scroll)
        split.setSizes([330, 560, 340])
        v = QVBoxLayout(w)
        v.addLayout(top)
        v.addWidget(split, 1)
        return w

    # ---------- loading ----------

    def load(self, letter_id: int) -> None:
        self.letter_id = letter_id
        with Session(self.engine) as s:
            letter = s.get(Letter, letter_id)
            role = f" · {escape(letter.role)}" if letter.role else ""
            self.title.setText(f"<b style='font-size:15px'>{escape(letter.company)}</b>{role}")
            self.link_job.setText("Linked to tracker" if letter.application_id
                                  else "Link to tracker job…")
            self.link.setText(letter.posting_url or "")
            self.posting.setPlainText(letter.posting_text or "")
            self.posting_view.setPlainText(letter.posting_text or "")
            positionings = list(s.scalars(select(Positioning)
                                          .where(Positioning.letter_id == letter_id)
                                          .order_by(Positioning.id)))
            rows = versions(s, letter)
            self._show_angle(positionings[-1] if positionings else None)
            self.version.blockSignals(True)
            self.version.clear()
            for r in rows:
                label = f"v{r.version}" + (" · approved" if r.approved else "") + (
                    f" · {r.revision_note}" if r.revision_note else "")
                self.version.addItem(label[:60], r.id)
            self.version.blockSignals(False)
            if rows:
                self.version.setCurrentIndex(len(rows) - 1)
                self._show_version(rows[-1])
            else:
                self._show_version(None)
        self.tabs.setCurrentIndex(2 if rows else 1 if positionings else 0)

    def _show_angle(self, row: Positioning | None) -> None:
        self.positioning_id = row.id if row else None
        if row is None:
            self.angle_table.set_rows([])
            self.details = {}
            for w in (self.hook, self.through):
                w.clear()
            self.corrections.blockSignals(True)
            self.corrections.clear()
            self.corrections.blockSignals(False)
            self.angle_checks.setText("No angle yet. Paste the posting and choose Write angle.")
            self._angle_dirty(False)
            return
        angle, details = load_angle(row)
        self.details = details
        self.angle_table.set_rows(angle.rows)
        self.hook.setText(angle.hook)
        self.through.setText(angle.through_line)
        self.corrections.blockSignals(True)
        self.corrections.setPlainText(angle.corrections)
        self.corrections.blockSignals(False)
        self.angle_checks.setText(_problems_html(details.get("fails", []),
                                                 details.get("warns", []), "Angle passes"))
        self._angle_dirty(False)

    def _show_version(self, row: CoverLetter | None) -> None:
        self.loaded_version_id = row.id if row else None
        draft = load_draft(row) if row else Draft("", [])
        self.salutation.blockSignals(True)
        self.body.blockSignals(True)
        self.salutation.setText(draft.salutation)
        self.body.setPlainText(draft.body)
        self.salutation.blockSignals(False)
        self.body.blockSignals(False)
        self.approved_label.setText("✓ Approved" if row and row.approved else "")
        self.current_extra = draft
        conf = draft.confirm
        self.confirm.setText("None." if not conf else
                             "<ul style='margin:0'>" + "".join(
                                 f"<li>{escape(c)}</li>" for c in conf) + "</ul>")
        self._show_questions(draft.questions)
        self.save_edit_btn.setEnabled(False)
        self._recheck()

    def _show_questions(self, questions: list[str]) -> None:
        while self.questions_box.count():
            widget = self.questions_box.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)  # gone now, not at the next event loop
                widget.deleteLater()
        self.answers: list[tuple[str, QLineEdit]] = []
        if not questions:
            self.questions_box.addWidget(QLabel("None."))
            return
        for q in questions:
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 4)
            label = QLabel(q)
            label.setWordWrap(True)
            answer = QLineEdit(placeholderText="Your answer")
            add = QPushButton("Add to my facts")
            add.clicked.connect(lambda _=False, q=q, a=answer: self._answer_to_fact(q, a))
            row = QHBoxLayout()
            row.addWidget(answer, 1)
            row.addWidget(add)
            v.addWidget(label)
            v.addLayout(row)
            self.questions_box.addWidget(box)
            self.answers.append((q, answer))

    # ---------- state ----------

    def _busy(self, busy: bool) -> None:
        for b in (self.fetch, self.write_angle_btn, self.rewrite_angle_btn,
                  self.write_letter_btn, self.revise_btn, self.approve_btn):
            b.setEnabled(not busy)
        if busy:
            self.status.setText("Working with Claude…")
        elif self.status.text().startswith("Working"):
            self.status.setText("")

    def _angle_edited(self, *_):
        self._angle_dirty(True)

    def _angle_dirty(self, dirty: bool) -> None:
        self.save_angle_btn.setEnabled(dirty)
        has_letter = self.version.count() > 0
        self.write_letter_btn.setText(
            ("Save and rewrite letter" if dirty else "Rewrite letter") if has_letter
            else ("Save and write letter" if dirty else "Write letter"))
        self.angle_is_dirty = dirty

    def _letter_edited(self, *_):
        self.save_edit_btn.setEnabled(True)
        self.recheck_timer.start()

    def editor_draft(self) -> Draft:
        extra = getattr(self, "current_extra", Draft("", []))
        return Draft(self.salutation.text().strip(), Draft.split(self.body.toPlainText()),
                     list(extra.fact_ids), list(extra.confirm), list(extra.questions))

    def _recheck(self) -> None:
        draft = self.editor_draft()
        words = len(" ".join(draft.paragraphs).split())
        self.words.setText(f"{words} words · {len(draft.paragraphs)} paragraphs")
        if self.letter_id is None or not draft.paragraphs:
            self.checks.setText("No letter yet.")
            return
        with Session(self.engine) as s:
            report = service.recheck(s, self.letter_id, draft)
        warns = list(report.warns)
        if report.needs_detail:
            warns.insert(0, "Under 250 words. Answer a question below or add a detail "
                            "rather than padding.")
        self.report = report
        self.checks.setText(_problems_html(report.fails, warns, "Passes every check"))

    def _fail(self, message: str) -> None:
        self.status.setText("")
        QMessageBox.warning(self, "Cover letter", message)

    # ---------- actions ----------

    def _fetch(self) -> None:
        link = self.link.text().strip()
        self.runner.run(lambda: fetch_posting(link), self._fetched, self._fail)

    def _fetched(self, posting) -> None:
        self.posting.setPlainText(posting.text)
        with Session(self.engine) as s, s.begin():
            service.set_posting(s, self.letter_id, posting.text, self.link.text())
        self.posting_view.setPlainText(posting.text)
        self.status.setText(f"Fetched from {posting.site}.")

    def _write_angle(self) -> None:
        with Session(self.engine) as s, s.begin():
            service.set_posting(s, self.letter_id, self.posting.toPlainText(),
                                self.link.text())
        self.posting_view.setPlainText(self.posting.toPlainText())
        try:
            with Session(self.engine) as s:
                job = service.angle_job(s, self.letter_id)
                backend = choose_backend(s)
        except Exception as e:  # ClaudeUnavailable or ValueError: messages are user-safe
            self._fail(str(e))
            return
        self.runner.run(lambda: write_angle(backend, job.posting, job.facts,
                                            company=job.company, role=job.role),
                        self._angle_written, self._fail)

    def _angle_written(self, result) -> None:
        with Session(self.engine) as s, s.begin():
            service.save_angle_result(s, self.letter_id, result)
        self.load(self.letter_id)
        self.tabs.setCurrentIndex(1)
        self.saved.emit()

    def current_angle(self) -> Angle:
        with Session(self.engine) as s:
            row = s.get(Positioning, self.positioning_id)
            base, _ = load_angle(row)
        return Angle(base.title, base.company, self.angle_table.rows(), self.hook.text().strip(),
                     self.through.text().strip(), self.corrections.toPlainText().strip())

    def _save_angle(self) -> bool:
        if self.positioning_id is None:
            return False
        with Session(self.engine) as s, s.begin():
            service.save_edited_angle(s, self.letter_id, self.current_angle())
        self.load(self.letter_id)
        self.tabs.setCurrentIndex(1)
        return True

    def _write_letter(self, note: str | None = None, previous: Draft | None = None) -> None:
        if getattr(self, "angle_is_dirty", False):
            self._save_angle()
        try:
            with Session(self.engine) as s:
                job = service.letter_job(s, self.letter_id)
                backend = choose_backend(s)
        except Exception as e:
            self._fail(str(e))
            return
        self.runner.run(
            lambda: write_letter(backend, job.angle, job.details, job.facts, job.used,
                                 note=note, previous=previous),
            lambda result: self._letter_written(result, job.positioning_id, note),
            self._fail)

    def _letter_written(self, result, positioning_id, note) -> None:
        with Session(self.engine) as s, s.begin():
            service.save_letter_result(s, self.letter_id, result, positioning_id, note)
        self.load(self.letter_id)
        self.tabs.setCurrentIndex(2)
        self.saved.emit()

    def _revise(self) -> None:
        note = self.note.toPlainText().strip()
        answered = [(q, a.text().strip()) for q, a in getattr(self, "answers", [])
                    if a.text().strip()]
        if answered:
            note = (note + "\n\n" if note else "") + "Answers to your questions:\n" + \
                "\n".join(f"Q: {q}\nA: {a}" for q, a in answered)
        if not note:
            self._fail("Write a note (or answer a question) to revise with.")
            return
        self._write_letter(note=note, previous=self.editor_draft())
        self.note.clear()

    def _version_chosen(self, index: int) -> None:
        if index < 0:
            return
        with Session(self.engine) as s:
            self._show_version(s.get(CoverLetter, self.version.itemData(index)))

    def _save_edit(self) -> int | None:
        draft = self.editor_draft()
        if not draft.paragraphs:
            return None
        with Session(self.engine) as s, s.begin():
            row = service.save_manual_edit(s, self.letter_id, draft)
            version_id = row.id
        self.load(self.letter_id)
        self.saved.emit()
        return version_id

    def _approve(self) -> None:
        version_id = self._save_edit() if self.save_edit_btn.isEnabled() else \
            self.loaded_version_id
        if version_id is None:
            self._fail("There's no letter to approve yet.")
            return
        self._recheck()
        report = getattr(self, "report", None)
        if report and report.fails:
            self._fail("Fix the problems under Checks first:\n- " + "\n- ".join(report.fails))
            return
        open_questions = [q for q, a in getattr(self, "answers", []) if not a.text().strip()]
        if (report and report.needs_detail) or open_questions:
            sure = QMessageBox.question(
                self, "Approve anyway?",
                "This letter is short or still has unanswered questions. Approve it as it "
                "is?")
            if sure != QMessageBox.StandardButton.Yes:
                return
        try:
            with Session(self.engine) as s, s.begin():
                pdf = service.approve_version(s, version_id)
        except (ValueError, OSError) as e:
            self._fail(str(e))
            return
        self.load(self.letter_id)
        self.saved.emit()
        box = QMessageBox(QMessageBox.Icon.Information, "Approved",
                          f"Saved the PDF:\n{pdf}", parent=self)
        open_folder = box.addButton("Open folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is open_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf.parent)))
        self.last_pdf = pdf

    def _answer_to_fact(self, question: str, answer: QLineEdit) -> None:
        if not answer.text().strip():
            self._fail("Type your answer first.")
            return
        with Session(self.engine) as s:
            places = service.known_places(s)
        dialog = AnswerToFactDialog(question, answer.text().strip(), places, self)
        if not dialog.exec():
            return
        try:
            with Session(self.engine) as s, s.begin():
                fact = service.add_answer_as_fact(s, dialog.text.toPlainText(),
                                                  dialog.where.currentText())
        except ValueError as e:
            self._fail(str(e))
            return
        self.status.setText(f"Added fact {fact.id!r}. Revise to use it.")

    def _link_job(self) -> None:
        dialog = LinkJobDialog(self.engine, self)
        if not dialog.exec():
            return
        with Session(self.engine) as s, s.begin():
            app_id = dialog.job.app_id()
            link_to_application(s, s.get(Letter, self.letter_id),
                                s.get(Application, app_id) if app_id else None)
        self.load(self.letter_id)
        self.saved.emit()


class LettersView(QWidget):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.runner = Runner(self)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Company", "Role", "Versions", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._chosen)
        new = QPushButton("New letter…")
        new.clicked.connect(self.new_letter)
        self.folder = QLabel()
        self.folder.setWordWrap(True)
        self.folder.setStyleSheet(f"color:{tone('muted')}")
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(new)
        lv.addWidget(self.table, 1)
        lv.addWidget(self.folder)

        self.editor = LetterEditor(engine, self.runner)
        self.editor.saved.connect(self.refresh)
        empty = QLabel("Choose a letter, start one with New letter, or right-click a job in "
                       "the Tracker and choose Write cover letter.")
        empty.setWordWrap(True)
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.right = QStackedWidget()
        self.right.addWidget(empty)
        self.right.addWidget(self.editor)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.right)
        split.setSizes([360, 1000])
        layout = QVBoxLayout(self)
        layout.addWidget(split)
        self.refresh()

    def refresh(self) -> None:
        keep = self.editor.letter_id
        with Session(self.engine) as s:
            rows = list_letters(s)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r in rows:
            i = self.table.rowCount()
            self.table.insertRow(i)
            status = "Approved" if r["approved"] else ("Draft" if r["versions"] else "Started")
            for c, text in enumerate((r["company"], r["role"], str(r["versions"]), status)):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, r["id"])
                self.table.setItem(i, c, item)
            if r["id"] == keep:
                self.table.selectRow(i)
        self.table.blockSignals(False)
        self.folder.setText(f"PDFs are saved to {config.letters_folder()} (change it in "
                            "Settings > Letters).")

    def _chosen(self) -> None:
        items = self.table.selectedItems()
        if items:
            self.open_letter(items[0].data(Qt.ItemDataRole.UserRole))

    def open_letter(self, letter_id: int) -> None:
        self.editor.load(letter_id)
        self.right.setCurrentWidget(self.editor)
        self.refresh()

    def open_application(self, app_id: int) -> None:
        with Session(self.engine) as s, s.begin():
            letter_id = service.open_for_application(s, app_id)
        self.open_letter(letter_id)

    def new_letter(self) -> None:
        dialog = NewLetterDialog(self.engine, self)
        if dialog.exec() and dialog.letter_id:
            self.open_letter(dialog.letter_id)
