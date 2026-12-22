"""Choose the database: a file on this computer or a PostgreSQL server.

"Connect" works only after "Test connection" passes for exactly the values shown.
The password is kept in the system keychain only if "Remember" is ticked.
"""

from dataclasses import asdict
from pathlib import Path

from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QRadioButton, QSpinBox,
                               QVBoxLayout)

from jobapp import config, keychain
from jobapp.config import ConnectionSettings
from jobapp.connection import test_connection


class ConnectionDialog(QDialog):
    def __init__(self, current: ConnectionSettings | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Connect to a database")
        self.setMinimumWidth(560)
        self.result_settings: ConnectionSettings | None = None
        self.result_password: str | None = None
        self._tested: tuple | None = None
        cur = current or ConnectionSettings()

        self.use_sqlite = QRadioButton("A file on this computer (SQLite)")
        self.use_pg = QRadioButton("A PostgreSQL server")
        group = QButtonGroup(self)
        group.addButton(self.use_sqlite)
        group.addButton(self.use_pg)

        self.path = QLineEdit(cur.sqlite_path)
        browse = QPushButton("Choose…")
        browse.clicked.connect(self._browse)
        self.move_legacy = QCheckBox(
            f"Move my existing database ({config.LEGACY_DB.name}) here")
        self.move_legacy.setVisible(config.LEGACY_DB.exists()
                                    and not Path(cur.sqlite_path).exists())
        self.move_legacy.setChecked(self.move_legacy.isVisible())
        file_box = QGroupBox("File")
        fl = QFormLayout(file_box)
        row = QHBoxLayout()
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        fl.addRow("Database file", row)
        fl.addRow("", self.move_legacy)

        self.host = QLineEdit(cur.host)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(cur.port)
        self.database = QLineEdit(cur.database)
        self.username = QLineEdit(cur.username)
        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.remember = QCheckBox("Remember the password in this computer's keychain")
        self.remember.setChecked(cur.remember_password)
        pg_box = QGroupBox("PostgreSQL")
        pl = QFormLayout(pg_box)
        pl.addRow("Host", self.host)
        pl.addRow("Port", self.port)
        pl.addRow("Database", self.database)
        pl.addRow("User", self.username)
        pl.addRow("Password", self.password)
        pl.addRow("", self.remember)
        self.file_box, self.pg_box = file_box, pg_box

        self.status = QLabel("Test the connection before connecting.")
        self.status.setWordWrap(True)
        test = QPushButton("Test connection")
        test.clicked.connect(self._test)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.connect_button = buttons.addButton("Connect", QDialogButtonBox.ButtonRole.AcceptRole)
        self.connect_button.setEnabled(False)
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        intro = QLabel("Job Tracker keeps your applications in a database you choose. "
                       "Every Job Tracker database has the same tables.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addWidget(self.use_sqlite)
        layout.addWidget(file_box)
        layout.addWidget(self.use_pg)
        layout.addWidget(pg_box)
        layout.addWidget(test)
        layout.addWidget(self.status)
        layout.addWidget(buttons)

        (self.use_pg if cur.kind == "postgresql" else self.use_sqlite).setChecked(True)
        self._kind_changed()
        self.use_sqlite.toggled.connect(self._kind_changed)
        for w in (self.path, self.host, self.database, self.username, self.password):
            w.textChanged.connect(self._edited)
        self.port.valueChanged.connect(self._edited)
        if cur.kind == "postgresql" and cur.remember_password:
            try:
                self.password.setText(keychain.get_db_password(cur) or "")
            except keychain.KeychainUnavailable:
                pass

    def settings(self) -> ConnectionSettings:
        return ConnectionSettings(
            kind="sqlite" if self.use_sqlite.isChecked() else "postgresql",
            sqlite_path=self.path.text().strip(), host=self.host.text().strip(),
            port=self.port.value(), database=self.database.text().strip(),
            username=self.username.text().strip(), remember_password=self.remember.isChecked())

    def _key(self) -> tuple:
        s = asdict(self.settings())
        s.pop("remember_password")
        return (tuple(sorted(s.items())), self.password.text(), self.move_legacy.isChecked())

    def _kind_changed(self) -> None:
        self.file_box.setEnabled(self.use_sqlite.isChecked())
        self.pg_box.setEnabled(self.use_pg.isChecked())
        self._edited()

    def _edited(self) -> None:
        self.connect_button.setEnabled(self._key() == self._tested)

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Database file", self.path.text(), "SQLite database (*.db *.sqlite)",
            options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.path.setText(path)

    def _test(self) -> None:
        s = self.settings()
        if s.kind == "sqlite" and self.move_legacy.isChecked():
            if Path(s.sqlite_path).exists():
                self.status.setText("That file already exists, so your old database can't "
                                    "be moved there. Choose another file or untick the box.")
                return
            s = ConnectionSettings(sqlite_path=str(config.LEGACY_DB))
        result = test_connection(s, self.password.text() or None)
        self.status.setText(result.message)
        self._tested = self._key() if result.ok else None
        self._edited()

    def _connect(self) -> None:
        s, password = self.settings(), self.password.text() or None
        if s.kind == "sqlite" and self.move_legacy.isChecked():
            try:
                config.move_legacy_db(Path(s.sqlite_path))
            except OSError as e:
                QMessageBox.warning(self, "Not moved", str(e))
                return
        if s.kind == "postgresql":
            try:
                if s.remember_password and password:
                    keychain.set_db_password(s, password)
                else:
                    keychain.delete_db_password(s)
            except keychain.KeychainUnavailable as e:
                QMessageBox.warning(self, "Password not saved",
                                    f"{e} You'll be asked for it each time.")
                s.remember_password = False
        config.save(s)
        self.result_settings, self.result_password = s, password
        self.accept()
