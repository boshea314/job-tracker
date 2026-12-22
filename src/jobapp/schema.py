"""Get a database ready for the app, or refuse it without changing anything.

Every user's database has the same tables. `prepare` handles four cases:
- empty: create the tables at the latest version
- this app's tables from before versioning (milestones 1-2): check, record the baseline, upgrade
- this app's tables at an older version: back up a SQLite file, then upgrade
- anything else (other tables, a newer version, missing tables): refuse
"""

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from .models import Base

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
BASELINE = "0001"
# Tables the baseline created; a pre-versioning database must have all of them.
BASELINE_TABLES = {"applications", "overnight_queue", "settings", "status_history",
                   "positionings", "cover_letters", "form_runs"}
APP_TABLES = set(Base.metadata.tables) | {"alembic_version"}
APP_VIEWS = {"tracking_template"}


class NotThisAppsDatabase(Exception):
    """The database holds something other than this app's tables. Nothing was changed."""


@dataclass
class Prepared:
    action: str  # "created", "upgraded", "adopted", "ready"
    backup: Path | None = None


def _config(connection) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.attributes["connection"] = connection
    return cfg


def head_revision() -> str:
    return ScriptDirectory.from_config(_config(None)).get_current_head()


def _known_revisions() -> set[str]:
    return {s.revision for s in ScriptDirectory.from_config(_config(None)).walk_revisions()}


def _sqlite_file(engine: Engine) -> Path | None:
    db = engine.url.database
    if engine.url.get_backend_name() != "sqlite" or not db or db == ":memory:":
        return None
    return Path(db)


def backup_sqlite(engine: Engine) -> Path | None:
    """Copy a SQLite file beside itself before changing it. Other databases: None."""
    path = _sqlite_file(engine)
    if path is None or not path.exists():
        return None
    engine.dispose()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.stem}.backup-{stamp}{path.suffix}")
    shutil.copy2(path, dest)
    return dest


def check(engine: Engine) -> str:
    """What `prepare` would do, without doing it. Raises NotThisAppsDatabase."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    foreign = sorted(tables - APP_TABLES)
    if foreign:
        shown = ", ".join(foreign[:5]) + ("…" if len(foreign) > 5 else "")
        raise NotThisAppsDatabase(
            f"This database has tables that aren't Job Tracker's ({shown}). "
            "Use an empty database or one made by Job Tracker.")
    if not tables:
        return "create"
    if "alembic_version" not in tables:
        missing = BASELINE_TABLES - tables
        cols = {c["name"] for c in insp.get_columns("applications")} if not missing else set()
        needed = {c.name for c in Base.metadata.tables["applications"].columns} - {"edited_in_app"}
        if missing or not needed <= cols:
            raise NotThisAppsDatabase(
                "This database has some of Job Tracker's tables but not all of them, "
                "so it wasn't changed.")
        return "adopt"
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    if current == head_revision():
        return "ready"
    if current not in _known_revisions():
        raise NotThisAppsDatabase(
            "This database was made by a newer version of Job Tracker. Update the app.")
    return "upgrade"


def prepare(engine: Engine) -> Prepared:
    action = check(engine)
    if action == "ready":
        return Prepared("ready")
    backup = None if action == "create" else backup_sqlite(engine)
    with engine.begin() as conn:
        cfg = _config(conn)
        if action == "adopt":
            cols = {c["name"] for c in inspect(conn).get_columns("applications")}
            if "edited_in_app" not in cols:  # added late in milestone 2
                conn.execute(text("ALTER TABLE applications ADD COLUMN edited_in_app "
                                  "BOOLEAN NOT NULL DEFAULT FALSE"))
            command.stamp(cfg, BASELINE)
        command.upgrade(cfg, "head")
    return Prepared({"create": "created", "adopt": "adopted", "upgrade": "upgraded"}[action],
                    backup)
