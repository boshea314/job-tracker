"""Import a CSV laid out like the Tracking Template (and optionally an Overnight Queue)."""

import csv
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QWidget)
from sqlalchemy.engine import Engine

from jobapp.constants import TRACKER_HEADER
from jobapp.importer import import_queue, import_tracker, retire_sheet


def save_template(path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow(TRACKER_HEADER)


class ImportError_(Exception):
    pass


def run_import(engine: Engine, tracker: Path, queue: Path | None, final: bool) -> str:
    """Import and return a readable report. The importer stops itself with SystemExit."""
    lines = []
    try:
        results = [("Tracker", import_tracker(engine, tracker))]
        if queue:
            results.append(("Queue", import_queue(engine, queue)))
        if final:
            retire_sheet(engine)
    except SystemExit as e:  # the importer's own refusals: wrong columns, retired, empty
        raise ImportError_(str(e)) from None
    for name, r in results:
        lines.append(f"{name}: {r.added} added, {r.updated} updated, {r.unchanged} unchanged, "
                     f"{r.missing} no longer in the file"
                     + (f", {r.kept} kept as edited in the app" if r.kept else ""))
        lines += [f"  check {w}" for w in r.warnings]
    if final:
        lines.append("This was the last import. The database is now the only record.")
    return "\n".join(lines)


def _picker(edit: QLineEdit, parent: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addWidget(edit, 1)
    browse = QPushButton("Browse…")
    browse.clicked.connect(lambda: _browse(edit, parent))
    row.addWidget(browse)
    return row


def _browse(edit: QLineEdit, parent: QWidget) -> None:
    path, _ = QFileDialog.getOpenFileName(parent, "Choose a CSV file", "", "CSV files (*.csv)")
    if path:
        edit.setText(path)


class ImportDialog(QDialog):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.imported = False
        self.setWindowTitle("Import CSV")
        self.setMinimumWidth(640)
        self.tracker = QLineEdit(placeholderText="Tracking Template CSV (required)")
        self.queue = QLineEdit(placeholderText="Overnight Queue CSV (optional)")
        self.final = QCheckBox("This is the last import: retire the sheet and refuse later "
                               "imports")
        self.report = QPlainTextEdit(readOnly=True)
        template = QPushButton("Save a blank template…")
        template.clicked.connect(self._template)

        form = QFormLayout(self)
        form.addRow("Tracker", _picker(self.tracker, self))
        form.addRow("Queue", _picker(self.queue, self))
        form.addRow("", self.final)
        form.addRow("", template)
        form.addRow(self.report)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        go = buttons.addButton("Import", QDialogButtonBox.ButtonRole.ApplyRole)
        go.clicked.connect(self._import)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _template(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save template", "tracking_template.csv",
                                              "CSV files (*.csv)")
        if path:
            save_template(Path(path))

    def _import(self) -> None:
        tracker = Path(self.tracker.text().strip()) if self.tracker.text().strip() else None
        queue = Path(self.queue.text().strip()) if self.queue.text().strip() else None
        if not tracker or not tracker.exists():
            QMessageBox.warning(self, "Import", "Choose the tracker CSV.")
            return
        if self.final.isChecked():
            if not queue:
                QMessageBox.warning(self, "Import", "The last import needs both files.")
                return
            sure = QMessageBox.question(
                self, "Last import",
                "After this import the database is the only record and later imports are "
                "refused. Continue?")
            if sure != QMessageBox.StandardButton.Yes:
                return
        try:
            self.report.setPlainText(run_import(self.engine, tracker, queue,
                                                self.final.isChecked()))
            self.imported = True
        except ImportError_ as e:
            self.report.setPlainText(f"Nothing was imported: {e}")
