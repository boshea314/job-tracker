"""Qt table model over the applications. Edits save straight to the database."""

from datetime import date

import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp.colors import AGE_HIGHLIGHT, REJECTION_COLORS, STATUS_COLORS
from jobapp.models import Application
from jobapp.stats import is_stale
from jobapp.tracker import Filters, filter_frame, load_frame, row_dict, update_application

# (field, header) in the sheet's column order, then the read-only extras.
COLUMNS = [
    ("company", "Company"), ("status", "Application Status"), ("role", "Role"),
    ("low_salary", "Low Salary"), ("high_salary", "High Salary"),
    ("date_submitted", "Date Submitted"), ("link", "Link to Job Req"),
    ("rejection_reason", "Rejection Reason"), ("notes", "Notes/Contact"),
    ("salary_period", "Pay"), ("board", "Board"), ("days", "Days"),
]
FIELDS = [f for f, _ in COLUMNS]
READ_ONLY = {"board", "days"}
SORT_ROLE = Qt.ItemDataRole.UserRole + 1


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v))


class TrackerModel(QAbstractTableModel):
    error = Signal(str)  # an edit was refused; the message says why
    changed = Signal()   # something was saved

    def __init__(self, engine: Engine, today: date | None = None, parent=None):
        super().__init__(parent)
        self.engine = engine
        self._today = today
        self.filters = Filters()
        self.include_missing = False
        self.frame = pd.DataFrame()
        self.view = pd.DataFrame()
        self.reload()

    @property
    def today(self) -> date:
        return self._today or date.today()

    # ---------- loading ----------

    def reload(self) -> None:
        self.beginResetModel()
        with Session(self.engine) as s:
            self.frame = load_frame(s, include_missing=self.include_missing)
        self.view = filter_frame(self.frame, self.filters).reset_index(drop=True)
        self.endResetModel()

    def set_filters(self, filters: Filters) -> None:
        self.filters = filters
        self.beginResetModel()
        self.view = filter_frame(self.frame, filters).reset_index(drop=True)
        self.endResetModel()

    def set_include_missing(self, on: bool) -> None:
        self.include_missing = on
        self.reload()

    def total(self) -> int:
        return len(self.frame)

    def stale_count(self) -> int:
        return sum(is_stale(s, d, self.today)
                   for s, d in zip(self.view["status"], self.view["date_submitted"]))

    def app_id(self, row: int) -> int:
        return int(self.view.at[row, "id"])

    def value(self, row: int, field: str):
        if field == "days":
            d = self.view.at[row, "date_submitted"]
            return None if _blank(d) else (self.today - d).days
        v = self.view.at[row, field]
        return None if _blank(v) else v

    # ---------- Qt model ----------

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.view)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section][1]
        return None

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if FIELDS[index.column()] not in READ_ONLY:
            base |= Qt.ItemFlag.ItemIsEditable
        return base

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, field = index.row(), FIELDS[index.column()]
        v = self.value(row, field)
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(field, v)
        if role == Qt.ItemDataRole.EditRole:
            if field == "date_submitted":
                return v.strftime("%m/%d/%Y") if v else ""
            if field in ("low_salary", "high_salary"):
                return "" if v is None else f"{v:,.2f}"
            return "" if v is None else str(v)
        if role == SORT_ROLE:
            return (v is None, v if v is not None else 0)
        if role in (Qt.ItemDataRole.BackgroundRole, Qt.ItemDataRole.ForegroundRole):
            colors = self._colors(row, field, v)
            if colors:
                bg, fg = colors
                return QBrush(QColor(bg if role == Qt.ItemDataRole.BackgroundRole else fg))
        if role == Qt.ItemDataRole.FontRole and field == "days" and self._stale(row):
            font = QFont()
            font.setBold(AGE_HIGHLIGHT[1] == "bold")
            return font
        if role == Qt.ItemDataRole.ToolTipRole and field in ("link", "notes", "role") and v:
            return str(v)
        if role == Qt.ItemDataRole.TextAlignmentRole and field in (
                "low_salary", "high_salary", "days"):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def _stale(self, row: int) -> bool:
        return is_stale(self.value(row, "status"), self.value(row, "date_submitted"), self.today)

    def _colors(self, row, field, v):
        if field == "status":
            return STATUS_COLORS.get(v)
        if field == "rejection_reason":
            return REJECTION_COLORS.get(v)
        if field in ("days", "date_submitted") and self._stale(row):
            return (AGE_HIGHLIGHT[0], "#000000")
        return None

    @staticmethod
    def _display(field, v):
        if v is None:
            return ""
        if field in ("low_salary", "high_salary"):
            return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"
        if field == "date_submitted":
            return v.strftime("%m/%d/%Y")
        return str(v)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        row, field = index.row(), FIELDS[index.column()]
        if field in READ_ONLY:
            return False
        if isinstance(value, str) and field in ("low_salary", "high_salary"):
            value = value.replace("$", "").replace(",", "").strip()
        app_id = self.app_id(row)
        try:
            with Session(self.engine) as s, s.begin():
                update_application(s, app_id, {field: value})
            with Session(self.engine) as s:
                fresh = row_dict(s.get(Application, app_id))
        except ValueError as e:
            self.error.emit(str(e))
            return False
        for k, v in fresh.items():
            if k in self.view.columns:
                if k in ("low_salary", "high_salary"):
                    v = float(v) if v is not None else float("nan")
                self.view.at[row, k] = v
        hit = self.frame.index[self.frame["id"] == app_id]
        for k in self.view.columns:
            self.frame.loc[hit, k] = self.view.at[row, k]
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))
        self.changed.emit()
        return True
