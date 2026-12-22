"""The Tracker page: filters, the editable grid, and the count line."""

from datetime import date
from urllib.parse import urlsplit

from PySide6.QtCore import QDate, QSortFilterProxyModel, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit,
                               QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMenu, QMessageBox, QStyledItemDelegate, QTableView, QToolButton,
                               QVBoxLayout, QWidget)

from jobapp.colors import REJECTION_COLORS, STATUS_COLORS
from jobapp.constants import PAY_PERIODS, REJECTION_REASONS, STATUSES
from jobapp.tracker import Filters

from .tracker_model import FIELDS, TrackerModel

PAY_CHOICES = [("All pay", "all"), ("Yearly", "year"), ("Hourly", "hour"), ("No salary", "none")]


class TrackerProxy(QSortFilterProxyModel):
    """Sorts on the real values (blanks last), not the displayed text."""

    def lessThan(self, left, right) -> bool:
        model: TrackerModel = self.sourceModel()
        field = FIELDS[left.column()]
        a, b = model.value(left.row(), field), model.value(right.row(), field)
        if a is None or b is None:
            # Blanks last in both directions. Qt reverses lessThan for descending order.
            descending = self.sortOrder() == Qt.SortOrder.DescendingOrder
            if a is None and b is None:
                return False
            return (a is None) == descending
        if isinstance(a, str):
            return a.lower() < str(b).lower()
        return a < b


class ComboDelegate(QStyledItemDelegate):
    """Dropdown with the sheet's colors on each choice."""

    def __init__(self, options: list[str], colors: dict[str, tuple[str, str]], blank: bool,
                 parent=None):
        super().__init__(parent)
        self.options, self.colors, self.blank = options, colors, blank

    def createEditor(self, parent, option, index):
        box = QComboBox(parent)
        if self.blank:
            box.addItem("")
        for text in self.options:
            box.addItem(text)
            if text in self.colors:
                bg, fg = self.colors[text]
                i = box.count() - 1
                box.setItemData(i, QBrush(QColor(bg)), Qt.ItemDataRole.BackgroundRole)
                box.setItemData(i, QBrush(QColor(fg)), Qt.ItemDataRole.ForegroundRole)
        return box

    def setEditorData(self, editor: QComboBox, index):
        editor.setCurrentText(index.data(Qt.ItemDataRole.EditRole) or "")
        editor.showPopup()

    def setModelData(self, editor: QComboBox, model, index):
        model.setData(index, editor.currentText() or None, Qt.ItemDataRole.EditRole)


class CheckMenuButton(QToolButton):
    """A button with a menu of checkable choices. Nothing checked means "all"."""
    changed = Signal()

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.label = label
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setMenu(QMenu(self))
        self.set_choices([])

    def set_choices(self, choices: list[str]) -> None:
        keep = self.selected()
        self.menu().clear()
        for c in choices:
            act = QAction(c, self.menu(), checkable=True)
            act.setChecked(c in keep)
            act.toggled.connect(self._toggled)
            self.menu().addAction(act)
        self._update_text()

    def selected(self) -> set[str]:
        return {a.text() for a in self.menu().actions() if a.isChecked()} if self.menu() else set()

    def _toggled(self) -> None:
        self._update_text()
        self.changed.emit()

    def _update_text(self) -> None:
        n = len(self.selected())
        self.setText(f"{self.label}: {'all' if n == 0 else n}  ▾")


class FilterBar(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.status = CheckMenuButton("Status")
        self.board = CheckMenuButton("Board")
        self.use_from, self.date_from = QCheckBox("From"), QDateEdit(calendarPopup=True)
        self.use_to, self.date_to = QCheckBox("To"), QDateEdit(calendarPopup=True)
        for d in (self.date_from, self.date_to):
            d.setDisplayFormat("MM/dd/yyyy")
            d.setDate(QDate.currentDate())
            d.setEnabled(False)
        self.search = QLineEdit(placeholderText="Search company or role")
        self.search.setClearButtonEnabled(True)
        self.pay = QComboBox()
        for label, value in PAY_CHOICES:
            self.pay.addItem(label, value)
        self.salary_min, self.salary_max = QDoubleSpinBox(), QDoubleSpinBox()
        for box, label in ((self.salary_min, "min"), (self.salary_max, "max")):
            box.setRange(0, 10_000_000)
            box.setPrefix("$")
            box.setDecimals(0)
            box.setSpecialValueText(f"any {label}")
            box.setEnabled(False)
        self.show_missing = QCheckBox("Rows no longer in the sheet")

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        for w in (self.status, self.board, self.use_from, self.date_from, self.use_to,
                  self.date_to, self.search, self.pay, self.salary_min, self.salary_max,
                  self.show_missing):
            row.addWidget(w)
        row.setStretchFactor(self.search, 1)

        self.status.changed.connect(self.changed)
        self.board.changed.connect(self.changed)
        self.use_from.toggled.connect(self.date_from.setEnabled)
        self.use_to.toggled.connect(self.date_to.setEnabled)
        for sig in (self.use_from.toggled, self.use_to.toggled, self.date_from.dateChanged,
                    self.date_to.dateChanged, self.search.textChanged,
                    self.salary_min.valueChanged, self.salary_max.valueChanged):
            sig.connect(self.changed)
        self.pay.currentIndexChanged.connect(self._pay_changed)

    def _pay_changed(self) -> None:
        period = self.pay.currentData()
        on = period in ("year", "hour")
        for box in (self.salary_min, self.salary_max):
            box.setEnabled(on)
            box.setSingleStep(1000 if period == "year" else 1)
        self.changed.emit()

    def filters(self) -> Filters:
        def qdate(w: QDateEdit) -> date:
            return w.date().toPython()
        pay = self.pay.currentData()
        salary_on = pay in ("year", "hour")
        return Filters(
            statuses=self.status.selected(), boards=self.board.selected(),
            date_from=qdate(self.date_from) if self.use_from.isChecked() else None,
            date_to=qdate(self.date_to) if self.use_to.isChecked() else None,
            search=self.search.text(), pay=pay,
            salary_min=(self.salary_min.value() or None) if salary_on else None,
            salary_max=(self.salary_max.value() or None) if salary_on else None,
        )


class TrackerView(QWidget):
    def __init__(self, model: TrackerModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.proxy = TrackerProxy(self)
        self.proxy.setSourceModel(model)
        self.filters = FilterBar()
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed
                                   | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        widths = {"company": 170, "status": 210, "role": 230, "low_salary": 95,
                  "high_salary": 95, "date_submitted": 105, "link": 160,
                  "rejection_reason": 230, "notes": 200, "salary_period": 60, "board": 110,
                  "days": 55}
        for i, f in enumerate(FIELDS):
            self.table.setColumnWidth(i, widths[f])
        self.table.setItemDelegateForColumn(
            FIELDS.index("status"), ComboDelegate(STATUSES, STATUS_COLORS, False, self))
        self.table.setItemDelegateForColumn(
            FIELDS.index("rejection_reason"),
            ComboDelegate(REJECTION_REASONS, REJECTION_COLORS, True, self))
        self.table.setItemDelegateForColumn(
            FIELDS.index("salary_period"), ComboDelegate(PAY_PERIODS, {}, True, self))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.count = QLabel()

        layout = QVBoxLayout(self)
        layout.addWidget(self.filters)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.count)

        self.filters.changed.connect(self._apply_filters)
        self.filters.show_missing.toggled.connect(self._show_missing)
        model.modelReset.connect(self._refresh_count)
        model.changed.connect(self._refresh_count)
        model.error.connect(lambda msg: QMessageBox.warning(self, "Not saved", msg))
        self.refresh_choices()
        self._refresh_count()
        self.table.sortByColumn(FIELDS.index("date_submitted"), Qt.SortOrder.DescendingOrder)

    def refresh_choices(self) -> None:
        present = set(self.model.frame["status"]) if len(self.model.frame) else set()
        self.filters.status.set_choices([s for s in STATUSES if s in present])
        boards = sorted(set(self.model.frame["board"])) if len(self.model.frame) else []
        self.filters.board.set_choices(boards)

    def reload(self) -> None:
        self.model.reload()
        self.refresh_choices()

    def _apply_filters(self) -> None:
        self.model.set_filters(self.filters.filters())

    def _show_missing(self, on: bool) -> None:
        self.model.set_include_missing(on)
        self.refresh_choices()

    def _refresh_count(self) -> None:
        self.count.setText(f"{self.model.rowCount()} of {self.model.total()} shown · "
                           f"{self.model.stale_count()} with no response after 35+ days "
                           "(shaded)")

    def _menu(self, pos) -> None:
        index = self.proxy.mapToSource(self.table.indexAt(pos))
        if not index.isValid():
            return
        link = self.model.value(index.row(), "link")
        menu = QMenu(self)
        act = menu.addAction("Open link in browser")
        act.setEnabled(bool(link) and urlsplit(str(link)).scheme in ("http", "https"))
        if menu.exec(self.table.viewport().mapToGlobal(pos)) == act:
            open_web_link(str(link))


def open_web_link(link: str) -> bool:
    """Open only http(s) links, so a pasted value can't launch a local file or program."""
    if urlsplit(link).scheme not in ("http", "https"):
        return False
    return QDesktopServices.openUrl(QUrl(link))
