"""The Tracker page: filters, the editable grid, and the count line."""

from datetime import date
from urllib.parse import urlsplit

from PySide6.QtCore import QDate, QEvent, QRect, QSortFilterProxyModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit,
                               QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMenu, QMessageBox, QStyle, QStyledItemDelegate,
                               QStyleOptionButton, QTableView, QToolButton, QVBoxLayout, QWidget)

from jobapp.colors import REJECTION_COLORS, STATUS_COLORS
from jobapp.constants import REJECTION_REASONS, STATUSES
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


class _Combo(QComboBox):
    popup_closed = Signal()

    def hidePopup(self) -> None:
        super().hidePopup()
        self.popup_closed.emit()


class ComboDelegate(QStyledItemDelegate):
    """A dropdown with the sheet's colors. One click opens it; picking a choice saves it."""

    def __init__(self, view: QAbstractItemView, options: list[str],
                 colors: dict[str, tuple[str, str]], blank: bool):
        super().__init__(view)
        self.view = view
        self.options, self.colors, self.blank = options, colors, blank

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        painter.save()
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        if fg is not None:
            painter.setPen(fg.color())
        painter.drawText(option.rect.adjusted(0, 0, -6, 0),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "▾")
        painter.restore()

    def editorEvent(self, event, model, option, index):
        if (event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton
                and index.flags() & Qt.ItemFlag.ItemIsEditable):
            self.view.setCurrentIndex(index)
            self.view.edit(index)
            return True
        return super().editorEvent(event, model, option, index)

    def createEditor(self, parent, option, index):
        box = _Combo(parent)
        if self.blank:
            box.addItem("")
        for text in self.options:
            box.addItem(text)
            if text in self.colors:
                bg, fg = self.colors[text]
                i = box.count() - 1
                box.setItemData(i, QBrush(QColor(bg)), Qt.ItemDataRole.BackgroundRole)
                box.setItemData(i, QBrush(QColor(fg)), Qt.ItemDataRole.ForegroundRole)
        box.activated.connect(lambda _: self.commitData.emit(box))
        # Close once the list is gone, whether a choice was picked or not.
        box.popup_closed.connect(lambda: QTimer.singleShot(0, lambda: self._close(box)))
        return box

    def _close(self, box: QComboBox) -> None:
        try:
            self.closeEditor.emit(box)
        except RuntimeError:  # already closed
            pass

    def setEditorData(self, editor: QComboBox, index):
        if editor.property("opened"):
            return
        editor.setProperty("opened", True)
        editor.setCurrentText(index.data(Qt.ItemDataRole.EditRole) or "")
        QTimer.singleShot(0, editor.showPopup)  # after the editor is placed in its cell

    def setModelData(self, editor: QComboBox, model, index):
        new = editor.currentText() or None
        if new != (index.data(Qt.ItemDataRole.EditRole) or None):
            model.setData(index, new, Qt.ItemDataRole.EditRole)


class LinkDelegate(QStyledItemDelegate):
    """The job link as an "Open posting" button. Right-click to edit or copy it."""

    LABEL = "Open posting ↗"

    def __init__(self, view: QAbstractItemView):
        super().__init__(view)
        self.view = view

    @staticmethod
    def _link(index) -> str:
        return index.data(Qt.ItemDataRole.EditRole) or ""

    @staticmethod
    def button_rect(rect: QRect) -> QRect:
        return rect.adjusted(4, 3, -4, -3)

    def paint(self, painter, option, index):
        link = self._link(index)
        if not link:
            super().paint(painter, option, index)
            return
        button = QStyleOptionButton()
        button.rect = self.button_rect(option.rect)
        button.text = self.LABEL if is_web_link(link) else "Not a web link"
        button.state = QStyle.StateFlag.State_Raised
        if is_web_link(link):
            button.state |= QStyle.StateFlag.State_Enabled
        style = option.widget.style() if option.widget else QGuiApplication.instance().style()
        style.drawControl(QStyle.ControlElement.CE_PushButton, button, painter, option.widget)

    def editorEvent(self, event, model, option, index):
        kind = event.type()
        if kind == QEvent.Type.MouseButtonDblClick:
            return True  # a double click opens the link once, not an editor
        if (kind == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton
                and self.button_rect(option.rect).contains(event.position().toPoint())):
            link = self._link(index)
            if is_web_link(link):
                open_web_link(link)
            return True
        return super().editorEvent(event, model, option, index)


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
    write_letter = Signal(int)  # application id
    fill_application = Signal(int)  # application id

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
        widths = {"company": 170, "status": 230, "role": 230, "low_salary": 95,
                  "high_salary": 95, "date_submitted": 105, "link": 130,
                  "rejection_reason": 250, "notes": 200, "board": 110, "days": 55}
        for i, f in enumerate(FIELDS):
            self.table.setColumnWidth(i, widths[f])
        self.table.setItemDelegateForColumn(
            FIELDS.index("status"), ComboDelegate(self.table, STATUSES, STATUS_COLORS, False))
        self.table.setItemDelegateForColumn(
            FIELDS.index("rejection_reason"),
            ComboDelegate(self.table, REJECTION_REASONS, REJECTION_COLORS, True))
        self.table.setItemDelegateForColumn(FIELDS.index("link"), LinkDelegate(self.table))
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
        view_index = self.table.indexAt(pos)
        index = self.proxy.mapToSource(view_index)
        if not index.isValid():
            return
        link = str(self.model.value(index.row(), "link") or "")
        menu = QMenu(self)
        open_act = menu.addAction("Open posting in browser")
        open_act.setEnabled(is_web_link(link))
        edit_act = menu.addAction("Edit link…" if link else "Add link…")
        copy_act = menu.addAction("Copy link")
        copy_act.setEnabled(bool(link))
        menu.addSeparator()
        letter_act = menu.addAction("Write cover letter")
        fill_act = menu.addAction("Fill application")
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen == open_act:
            open_web_link(link)
        elif chosen == edit_act:
            self.table.edit(view_index.siblingAtColumn(FIELDS.index("link")))
        elif chosen == copy_act:
            QGuiApplication.clipboard().setText(link)
        elif chosen == letter_act:
            self.write_letter.emit(self.model.app_id(index.row()))
        elif chosen == fill_act:
            self.fill_application.emit(self.model.app_id(index.row()))


def is_web_link(link: str) -> bool:
    return urlsplit(link).scheme in ("http", "https") and bool(urlsplit(link).netloc)


def open_web_link(link: str) -> bool:
    """Open only http(s) links, so a pasted value can't launch a local file or program."""
    if not is_web_link(link):
        return False
    return QDesktopServices.openUrl(QUrl(link))
