"""Start the desktop app: connect to the user's database, then open the main window."""

import sys

from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMessageBox
from sqlalchemy.exc import SQLAlchemyError

from jobapp import config, keychain
from jobapp.config import ConnectionSettings
from jobapp.db import open_database, resolve_url
from jobapp.schema import NotThisAppsDatabase

from .connection_dialog import ConnectionDialog
from .main_window import MainWindow


def _password_for(settings: ConnectionSettings) -> str | None:
    if not settings.needs_password():
        return None
    if settings.remember_password:
        try:
            if saved := keychain.get_db_password(settings):
                return saved
        except keychain.KeychainUnavailable:
            pass
    text, ok = QInputDialog.getText(None, "Database password",
                                    f"Password for {settings.label()}:",
                                    QLineEdit.EchoMode.Password)
    return text if ok else None


def connect(settings: ConnectionSettings | None, password: str | None = None):
    """Open the database, asking for a new connection until one works or the user quits."""
    while True:
        if config.env_url() is None and settings is None:
            dialog = ConnectionDialog()
            if not dialog.exec():
                return None, None
            settings, password = dialog.result_settings, dialog.result_password
        try:
            if password is None and settings is not None and config.env_url() is None:
                password = _password_for(settings)
            engine, prepared = open_database(resolve_url(settings, password))
        except (NotThisAppsDatabase, SQLAlchemyError) as e:
            message = str(e) if isinstance(e, NotThisAppsDatabase) else \
                "Couldn't open the database. Check the connection and try again."
            QMessageBox.warning(None, "Job Tracker", message)
            if config.env_url() is not None:
                return None, None
            dialog = ConnectionDialog(settings)
            if not dialog.exec():
                return None, None
            settings, password = dialog.result_settings, dialog.result_password
            continue
        if prepared.action in ("upgraded", "adopted"):
            note = f"\n\nA backup was saved first:\n{prepared.backup}" if prepared.backup else ""
            QMessageBox.information(None, "Job Tracker",
                                    f"Your database was upgraded to this version.{note}")
        return engine, settings


def self_test() -> int:
    """Start everything against a throwaway database, then exit. Used to check a build."""
    import tempfile
    from pathlib import Path

    from jobapp.schema import MIGRATIONS

    app = QApplication.instance() or QApplication(sys.argv)
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{(Path(tmp) / 'selftest.db').as_posix()}"
        engine, prepared = open_database(url)
        window = MainWindow(engine, ConnectionSettings(sqlite_path=str(Path(tmp) / "x.db")))
        window.show()
        app.processEvents()
        import anthropic  # the letters need it in a built app

        from importlib.resources import files

        from jobapp.forms import page as forms_page
        from jobapp.letters.writer import prompt
        driver = files("playwright") / "driver"
        forms_ok = bool(forms_page.GUARD and forms_page.DISCOVER) and driver.is_dir() and any(
            p.name.startswith("node") for p in driver.iterdir())
        ok = (prepared.action == "created" and MIGRATIONS.is_dir() and bool(anthropic.Anthropic)
              and window.model.rowCount() == 0 and bool(prompt("rules")) and forms_ok)
        window.close()
        engine.dispose()
    if sys.stdout is not None:  # a windowed Windows build has no console
        print("self-test ok" if ok else "self-test FAILED")
    return 0 if ok else 1


def main() -> None:
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    app = QApplication(sys.argv)
    app.setApplicationName("Job Tracker")
    settings = config.load()
    engine, settings = connect(settings)
    if engine is None:
        return
    window = MainWindow(engine, settings)
    state = {"window": window}

    def change_database() -> None:
        dialog = ConnectionDialog(settings, state["window"])
        if not dialog.exec():
            return
        new_engine, new_settings = connect(dialog.result_settings, dialog.result_password)
        if new_engine is None:
            return
        old = state["window"]
        state["window"] = MainWindow(new_engine, new_settings)
        state["window"].change_database.connect(change_database)
        state["window"].show()
        old.close()
        old.engine.dispose()

    window.change_database.connect(change_database)
    window.show()
    sys.exit(app.exec())
