"""Settings: database connection, profile, facts, used sentences, and the user's API key."""

import shutil
import sys
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp import config, keychain
from jobapp.config import ConnectionSettings
from jobapp.forms import service as forms_service
from jobapp.letters import claude as claude_models
from jobapp.letters.facts import Fact
from .searches_view import SearchesTab
from jobapp.userdata import (FACT_KINDS, FACT_STATUSES, get_facts, get_profile,
                             get_stock_sentences, import_facts_yaml, import_profile_yaml,
                             import_stock_sentences_yaml, save_facts, save_profile,
                             save_stock_sentences)

# (label, path into the profile dict)
PROFILE_FIELDS = [
    ("First name", ("name", "first")), ("Last name", ("name", "last")),
    ("Email", ("email",)), ("Phone", ("phone",)), ("LinkedIn", ("linkedin",)),
    ("City (as forms should show it)", ("city",)),
    ("Street", ("mailing_address", "street")), ("Address city", ("mailing_address", "city")),
    ("State", ("mailing_address", "state")), ("ZIP", ("mailing_address", "zip")),
    ("Current company", ("current", "company")), ("Current title", ("current", "title")),
    ("Notice period", ("notice",)),
    ("Country", ("country",)), ("Website", ("website",)),
    ("School", ("education", "school")), ("Degree", ("education", "degree")),
    ("Field of study", ("education", "discipline")),
    ("Gender (self-ID)", ("self_identification", "gender")),
    ("Hispanic or Latino (self-ID)", ("self_identification", "hispanic")),
    ("Race (self-ID)", ("self_identification", "race")),
    ("Veteran status (self-ID)", ("self_identification", "veteran")),
    ("Disability status (self-ID)", ("self_identification", "disability")),
    ("Resume file (Linux)", ("resume_path", "linux")),
    ("Resume file (Windows)", ("resume_path", "windows")),
]
CURRENT_SYSTEM = "windows" if sys.platform.startswith("win") else "linux"
YES_NO = [("", None), ("Yes", True), ("No", False)]
YES_NO_FIELDS = [("Authorized to work in the US", ("work_authorized_us",)),
                 ("Needs sponsorship", ("needs_sponsorship",)),
                 ("Willing to relocate", ("relocate",))]


def _get(data: dict, path: tuple):
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _set(data: dict, path: tuple, value) -> None:
    for key in path[:-1]:
        if not isinstance(data.get(key), dict):
            data[key] = {}   # e.g. an old empty education list becomes one entry
        data = data[key]
    data[path[-1]] = value


def _ask_file(parent, title: str) -> Path | None:
    path, _ = QFileDialog.getOpenFileName(parent, title, "", "YAML files (*.yaml *.yml)")
    return Path(path) if path else None


class ProfileTab(QWidget):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.edits: dict[tuple, QLineEdit] = {}
        self.choices: dict[tuple, QComboBox] = {}
        form = QFormLayout(self)
        form.addRow(QLabel("Self-ID answers left blank are filled with the form's decline "
                           "option, or left for you."))
        form.addRow(QLabel("Used to fill application forms and sign cover letters. Stored in "
                           "your database."))
        self.browse: dict[tuple, QPushButton] = {}
        for label, path in PROFILE_FIELDS:
            self.edits[path] = QLineEdit()
            if path[0] == "resume_path":
                form.addRow(label, self._file_row(path))
            else:
                form.addRow(label, self.edits[path])
        for label, path in YES_NO_FIELDS:
            box = QComboBox()
            for text, value in YES_NO:
                box.addItem(text, value)
            self.choices[path] = box
            form.addRow(label, box)
        row = QHBoxLayout()
        save, imp = QPushButton("Save profile"), QPushButton("Import from file…")
        save.clicked.connect(self.save)
        imp.clicked.connect(self._import)
        row.addWidget(save)
        row.addWidget(imp)
        row.addStretch(1)
        form.addRow(row)
        self.load()

    def _file_row(self, path: tuple) -> QWidget:
        """A resume path: chosen with Browse on the system it belongs to."""
        edit = self.edits[path]
        edit.setReadOnly(True)
        edit.setPlaceholderText("No file chosen")
        browse, clear = QPushButton("Browse…"), QPushButton("Clear")
        browse.clicked.connect(lambda: self._choose_file(path))
        clear.clicked.connect(edit.clear)
        if path[1] != CURRENT_SYSTEM:
            browse.setEnabled(False)
            browse.setToolTip(f"Choose this file when running Job Tracker on "
                              f"{path[1].capitalize()}.")
        self.browse[path] = browse
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        row.addWidget(browse)
        row.addWidget(clear)
        return box

    def _choose_file(self, path: tuple) -> None:
        current = self.edits[path].text()
        start = str(Path(current).parent) if current else str(Path.home())
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Choose your resume", start,
            "Resumes (*.pdf *.docx *.doc *.rtf *.txt);;All files (*)")
        if chosen:
            self.edits[path].setText(str(Path(chosen)))

    def load(self) -> None:
        with Session(self.engine) as s:
            self.data = get_profile(s)
        for path, edit in self.edits.items():
            edit.setText(str(_get(self.data, path) or ""))
        for path, box in self.choices.items():
            box.setCurrentIndex(max(0, box.findData(_get(self.data, path))))

    def save(self) -> None:
        data = dict(self.data)  # keeps fields this form doesn't show
        for path, edit in self.edits.items():
            _set(data, path, edit.text().strip())
        for path, box in self.choices.items():
            _set(data, path, box.currentData())
        with Session(self.engine) as s, s.begin():
            save_profile(s, data)
        self.data = data
        QMessageBox.information(self, "Profile", "Saved.")

    def _import(self) -> None:
        if path := _ask_file(self, "Import profile"):
            try:
                with Session(self.engine) as s, s.begin():
                    import_profile_yaml(s, path)
            except (ValueError, OSError) as e:
                QMessageBox.warning(self, "Not imported", str(e))
                return
            self.load()


FACT_COLUMNS = ["id", "kind", "status", "where", "text", "numbers", "only_for", "note",
                "question"]


class FactsTab(QWidget):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.table = QTableWidget(0, len(FACT_COLUMNS))
        self.table.setHorizontalHeaderLabels(
            ["Id", "Kind", "Status", "Where", "Text", "Numbers (comma-separated)", "Only for",
             "Note", "Question"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(4, 420)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "The only facts and numbers cover letters may use. Status \"confirm\" keeps a fact "
            "hidden until you answer its question. \"Only for\" limits it to healthcare or "
            "operations roles."))
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        for text, slot in (("Add fact", self._add), ("Remove selected", self._remove),
                           ("Save facts", self.save), ("Import from file…", self._import)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        layout.addLayout(row)
        self.load()

    def _combo(self, options, value) -> QComboBox:
        box = QComboBox()
        box.addItems(list(options))
        box.setCurrentText(value or "")
        return box

    def _add_row(self, f: Fact | None = None) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        f = f or Fact(id="", kind="support", status="ok", where="", text="")
        values = {"id": f.id, "where": f.where, "text": f.text, "numbers": ", ".join(f.numbers),
                  "note": f.note or "", "question": f.question or ""}
        for c, key in enumerate(FACT_COLUMNS):
            if key == "kind":
                self.table.setCellWidget(r, c, self._combo(FACT_KINDS, f.kind))
            elif key == "status":
                self.table.setCellWidget(r, c, self._combo(FACT_STATUSES, f.status))
            elif key == "only_for":
                self.table.setCellWidget(r, c, self._combo(["", "healthcare", "operations"],
                                                           f.only_for))
            else:
                self.table.setItem(r, c, QTableWidgetItem(values[key]))

    def facts(self) -> list[Fact]:
        out = []
        for r in range(self.table.rowCount()):
            text = lambda key: (self.table.item(r, FACT_COLUMNS.index(key)).text().strip()
                                if self.table.item(r, FACT_COLUMNS.index(key)) else "")
            combo = lambda key: self.table.cellWidget(r, FACT_COLUMNS.index(key)).currentText()
            out.append(Fact(
                id=text("id"), kind=combo("kind"), status=combo("status"), where=text("where"),
                text=text("text"),
                numbers=tuple(n.strip() for n in text("numbers").split(",") if n.strip()),
                only_for=combo("only_for") or None, note=text("note") or None,
                question=text("question") or None))
        return out

    def load(self) -> None:
        self.table.setRowCount(0)
        with Session(self.engine) as s:
            for f in get_facts(s).values():
                self._add_row(f)

    def _add(self) -> None:
        self._add_row()
        self.table.scrollToBottom()

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    def save(self) -> None:
        try:
            with Session(self.engine) as s, s.begin():
                save_facts(s, self.facts())
        except ValueError as e:
            QMessageBox.warning(self, "Not saved", str(e).replace("; ", "\n"))
            return
        QMessageBox.information(self, "Facts", "Saved.")

    def _import(self) -> None:
        if path := _ask_file(self, "Import facts"):
            try:
                with Session(self.engine) as s, s.begin():
                    n = import_facts_yaml(s, path)
            except (ValueError, OSError, TypeError) as e:
                QMessageBox.warning(self, "Not imported", str(e))
                return
            self.load()
            QMessageBox.information(self, "Facts", f"Imported {n} facts.")


class SentencesTab(QWidget):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.text = QPlainTextEdit()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Sentences already used in letters, one per line. New letters "
                                "may not repeat or closely reword them."))
        layout.addWidget(self.text, 1)
        row = QHBoxLayout()
        save, imp = QPushButton("Save"), QPushButton("Import from file…")
        save.clicked.connect(self.save)
        imp.clicked.connect(self._import)
        row.addWidget(save)
        row.addWidget(imp)
        row.addStretch(1)
        layout.addLayout(row)
        self.load()

    def load(self) -> None:
        with Session(self.engine) as s:
            self.text.setPlainText("\n".join(get_stock_sentences(s)))

    def save(self) -> None:
        with Session(self.engine) as s, s.begin():
            save_stock_sentences(s, self.text.toPlainText().splitlines())
        QMessageBox.information(self, "Used sentences", "Saved.")

    def _import(self) -> None:
        if path := _ask_file(self, "Import used sentences"):
            with Session(self.engine) as s, s.begin():
                import_stock_sentences_yaml(s, path)
            self.load()


class ClaudeTab(QWidget):
    """The user's own Claude API key. Saved to the keychain; never shown again."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password,
                             placeholderText="sk-ant-…")
        self.state = QLabel()
        self.state.setWordWrap(True)
        save, remove = QPushButton("Save key"), QPushButton("Remove key")
        save.clicked.connect(self.save)
        remove.clicked.connect(self.remove)
        form = QFormLayout(self)
        form.addRow(QLabel(
            "Cover letters need Claude. Use your own API key from your Anthropic account, or "
            "have Claude Code installed and signed in. Your key is stored only in this "
            "computer's keychain. It is never written to your database, a file or a log, and "
            "it is never shown again."))
        form.addRow("API key", self.key)
        row = QHBoxLayout()
        row.addWidget(save)
        row.addWidget(remove)
        row.addStretch(1)
        form.addRow(row)
        form.addRow("Status", self.state)
        self.refresh()

    def refresh(self) -> None:
        try:
            has_key = bool(keychain.get_api_key())
            keychain_ok = True
        except keychain.KeychainUnavailable:
            has_key, keychain_ok = False, False
        cli = shutil.which("claude")
        parts = ["An API key is saved." if has_key else "No API key saved."]
        if not keychain_ok:
            parts.append("This computer's keychain isn't available, so a key can't be saved.")
        parts.append("Claude Code is installed." if cli else "Claude Code isn't installed.")
        self.state.setText(" ".join(parts))

    def save(self) -> None:
        try:
            keychain.set_api_key(self.key.text())
        except (ValueError, keychain.KeychainUnavailable) as e:
            QMessageBox.warning(self, "Key not saved", str(e))
            return
        finally:
            self.key.clear()
        self.refresh()

    def remove(self) -> None:
        try:
            keychain.delete_api_key()
        except keychain.KeychainUnavailable as e:
            QMessageBox.warning(self, "Key not removed", str(e))
        self.refresh()


class LettersTab(QWidget):
    """Where approved PDFs go (this computer) and which Claude model writes letters."""

    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.folder = QLineEdit(str(config.letters_folder()))
        self.folder.setReadOnly(True)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        self.model = QComboBox()
        for label, model in claude_models.MODEL_CHOICES:
            self.model.addItem(label, model)
        with Session(engine) as s:
            self.model.setCurrentIndex(max(0, self.model.findData(claude_models.get_model(s))))
        self.model.currentIndexChanged.connect(self._model_changed)
        self.route = QComboBox()
        for label, route in claude_models.ROUTE_CHOICES:
            self.route.addItem(label, route)
        with Session(engine) as s:
            self.route.setCurrentIndex(max(0, self.route.findData(claude_models.get_route(s))))
        self.route.currentIndexChanged.connect(self._route_changed)
        found = claude_models.find_claude_code()
        self.route_note = QLabel("Claude Code is installed." if found else
                                 "Claude Code isn't installed, so your API key is used.")
        form = QFormLayout(self)
        form.addRow(QLabel("Approved letters are saved as PDFs in this folder on this "
                           "computer."))
        form.addRow("PDF folder", row)
        self.form_letters = QComboBox()
        for label, mode in forms_service.LETTER_MODES:
            self.form_letters.addItem(label, mode)
        with Session(engine) as s:
            self.form_letters.setCurrentIndex(
                max(0, self.form_letters.findData(forms_service.letter_mode(s))))
        self.form_letters.currentIndexChanged.connect(self._form_letters_changed)
        form.addRow("Cover letters in forms", self.form_letters)
        form.addRow("Write letters with", self.route)
        form.addRow("", self.route_note)
        form.addRow("Claude model", self.model)

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Folder for cover letter PDFs",
                                                  self.folder.text())
        if chosen:
            config.set_letters_folder(Path(chosen))
            self.folder.setText(str(Path(chosen)))

    def _form_letters_changed(self) -> None:
        with Session(self.engine) as s, s.begin():
            forms_service.set_letter_mode(s, self.form_letters.currentData())

    def _route_changed(self) -> None:
        with Session(self.engine) as s, s.begin():
            claude_models.set_route(s, self.route.currentData())

    def _model_changed(self) -> None:
        with Session(self.engine) as s, s.begin():
            claude_models.set_model(s, self.model.currentData())


class SettingsView(QTabWidget):
    change_database = Signal()

    def __init__(self, engine: Engine, settings: ConnectionSettings | None, parent=None):
        super().__init__(parent)
        conn = QWidget()
        box = QVBoxLayout(conn)
        label = settings.label() if settings else "Set by DATABASE_URL"
        box.addWidget(QLabel(f"Connected to {label}."))
        change = QPushButton("Change database…")
        change.clicked.connect(self.change_database)
        row = QHBoxLayout()
        row.addWidget(change)
        row.addStretch(1)
        box.addLayout(row)
        box.addStretch(1)
        self.addTab(conn, "Database")
        self.profile = ProfileTab(engine)
        self.facts = FactsTab(engine)
        self.sentences = SentencesTab(engine)
        self.claude = ClaudeTab()
        self.addTab(self.profile, "Profile")
        self.addTab(self.facts, "Facts")
        self.addTab(self.sentences, "Used sentences")
        self.letters = LettersTab(engine)
        self.addTab(self.letters, "Letters")
        self.searches = SearchesTab(engine)
        self.addTab(self.searches, "Searches")
        self.addTab(self.claude, "Claude API key")
