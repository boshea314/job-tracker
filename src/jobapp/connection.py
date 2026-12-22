"""Try a connection before saving it. Used by the "Test connection" button."""

from dataclasses import dataclass

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from .config import ConnectionSettings
from .schema import NotThisAppsDatabase, check

MESSAGES = {
    "create": "Connected. The database is empty: Job Tracker will create its tables.",
    "ready": "Connected. This is a Job Tracker database and it's up to date.",
    "adopt": "Connected. This is a Job Tracker database from an earlier version: it will be "
             "upgraded, after a backup if it's a file.",
    "upgrade": "Connected. This Job Tracker database will be upgraded, after a backup if it's "
               "a file.",
}


@dataclass
class TestResult:
    ok: bool
    message: str


def _scrub(message: str, password: str | None) -> str:
    """Error text from a driver must never show the password."""
    if password:
        message = message.replace(password, "***")
    return message.splitlines()[0] if message else "Unknown error"


def test_connection(settings: ConnectionSettings, password: str | None = None) -> TestResult:
    if settings.kind == "postgresql" and not (settings.host and settings.database):
        return TestResult(False, "Enter the host and database name.")
    if settings.kind == "sqlite" and not settings.sqlite_path.strip():
        return TestResult(False, "Choose a file for the database.")
    engine = create_engine(settings.url(password))
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return TestResult(True, MESSAGES[check(engine)])
    except NotThisAppsDatabase as e:
        return TestResult(False, str(e))
    except SQLAlchemyError as e:
        return TestResult(False, "Couldn't connect: " + _scrub(str(e.orig or e), password))
    finally:
        engine.dispose()
