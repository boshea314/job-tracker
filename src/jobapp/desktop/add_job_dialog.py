"""Add a job by hand, with the duplicate check."""

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jobapp.constants import PAY_PERIODS, STATUSES
from jobapp.tracker import add_application, find_duplicates


class AddJobDialog(QDialog):
    def __init__(self, engine: Engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.setWindowTitle("Add job")
        self.setMinimumWidth(520)
        self.link = QLineEdit(placeholderText="https://…")
        self.company = QLineEdit()
        self.role = QLineEdit()
        self.status = QComboBox()
        self.status.addItem("Choose status…", None)
        for s in STATUSES:
            self.status.addItem(s, s)
        self.has_date = QCheckBox("Submitted on")
        self.date = QDateEdit(QDate.currentDate(), calendarPopup=True)
        self.date.setDisplayFormat("MM/dd/yyyy")
        self.date.setEnabled(False)
        self.has_date.toggled.connect(self.date.setEnabled)
        self.low, self.high = QDoubleSpinBox(), QDoubleSpinBox()
        for box in (self.low, self.high):
            box.setRange(0, 10_000_000)
            box.setDecimals(2)
            box.setPrefix("$")
            box.setSpecialValueText("none")
        self.pay = QComboBox()
        self.pay.addItem("auto", None)
        for p in PAY_PERIODS:
            self.pay.addItem(p, p)
        self.notes = QLineEdit()

        form = QFormLayout(self)
        form.addRow("Link to job req", self.link)
        form.addRow("Company *", self.company)
        form.addRow("Role", self.role)
        form.addRow("Application status *", self.status)
        dates = QHBoxLayout()
        dates.addWidget(self.has_date)
        dates.addWidget(self.date)
        form.addRow("Date", dates)
        pay = QHBoxLayout()
        for w in (self.low, self.high, self.pay):
            pay.addWidget(w)
        form.addRow("Salary (low, high, pay)", pay)
        form.addRow("Notes/Contact", self.notes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_button = buttons.addButton("Add job", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self._add)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> dict:
        values = dict(link=self.link.text(), company=self.company.text(),
                      role=self.role.text(), status=self.status.currentData(),
                      date_submitted=self.date.date().toPython() if self.has_date.isChecked()
                      else None,
                      low_salary=self.low.value() or None, high_salary=self.high.value() or None,
                      notes=self.notes.text())
        if self.pay.currentData():
            values["salary_period"] = self.pay.currentData()
        return values

    def _add(self) -> None:
        values = self.values()
        if not values["company"].strip() or values["status"] is None:
            QMessageBox.warning(self, "Add job", "Company and status are needed.")
            return
        with Session(self.engine) as s:
            dups = [f"• {d.app.company} · {d.app.role or 'no role'} · {d.app.status} · "
                    f"{d.app.date_submitted.strftime('%m/%d/%Y') if d.app.date_submitted else 'no date'}"
                    f" ({d.reason})"
                    for d in find_duplicates(s, values["link"], values["company"],
                                             values["role"])]
        if dups:
            box = QMessageBox(QMessageBox.Icon.Warning, "Possible duplicate",
                              "This may already be in your tracker:\n\n" + "\n".join(dups),
                              parent=self)
            anyway = box.addButton("Add anyway", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is not anyway:
                return
        try:
            with Session(self.engine) as s, s.begin():
                add_application(s, **values)
        except ValueError as e:
            QMessageBox.warning(self, "Not added", str(e))
            return
        self.accept()
