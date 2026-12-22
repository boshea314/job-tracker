"""Where the user's database is. Saved in their config folder, never with the password."""

import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from platformdirs import user_config_path, user_data_path
from sqlalchemy.engine import URL, make_url

APP_NAME = "JobTracker"
CONFIG_DIR = user_config_path(APP_NAME, appauthor=False)
DATA_DIR = user_data_path(APP_NAME, appauthor=False)
CONFIG_FILE = CONFIG_DIR / "connection.json"
DEFAULT_SQLITE = DATA_DIR / "jobtracker.db"
# Where milestones 1-2 kept the database, in a source checkout.
LEGACY_DB = Path(__file__).resolve().parents[2] / "data" / "jobapp.db"


@dataclass
class ConnectionSettings:
    kind: str = "sqlite"  # "sqlite" or "postgresql"
    sqlite_path: str = field(default_factory=lambda: str(DEFAULT_SQLITE))
    host: str = "localhost"
    port: int = 5432
    database: str = ""
    username: str = ""
    remember_password: bool = False

    def url(self, password: str | None = None) -> URL:
        if self.kind == "sqlite":
            return URL.create("sqlite", database=str(Path(self.sqlite_path)))
        if self.kind == "postgresql":
            return URL.create("postgresql+psycopg", username=self.username or None,
                              password=password or None, host=self.host,
                              port=self.port, database=self.database)
        raise ValueError(f"Unknown database kind {self.kind!r}")

    def keyring_account(self) -> str:
        """Names the saved password in the keychain. Contains no secret."""
        return f"db:{self.username}@{self.host}:{self.port}/{self.database}"

    def label(self) -> str:
        if self.kind == "sqlite":
            return f"SQLite: {Path(self.sqlite_path).name}"
        return f"PostgreSQL: {self.username}@{self.host}/{self.database}"

    def needs_password(self) -> bool:
        return self.kind == "postgresql"


def load(path: Path = CONFIG_FILE) -> ConnectionSettings | None:
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    known = ConnectionSettings.__dataclass_fields__
    return ConnectionSettings(**{k: v for k, v in raw.items() if k in known})


def save(settings: ConnectionSettings, path: Path = CONFIG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")


def env_url() -> URL | None:
    """DATABASE_URL overrides the saved settings, for development and tests."""
    raw = os.environ.get("DATABASE_URL")
    return make_url(raw) if raw else None


def move_legacy_db(dest: Path = DEFAULT_SQLITE, legacy: Path = LEGACY_DB) -> Path:
    """Copy the pre-desktop database into the app's data folder and retire the old file.

    The old file is renamed, not deleted, so nothing keeps using it by mistake.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise FileExistsError(f"{dest} already exists; nothing was moved.")
    shutil.copy2(legacy, dest)
    legacy.rename(legacy.with_name(legacy.name + ".moved-to-app-folder"))
    return dest
