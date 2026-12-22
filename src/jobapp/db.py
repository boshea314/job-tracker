"""Open the user's database, ready for use. The one way the app gets an engine."""

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine, make_url

from . import config, keychain
from .schema import Prepared, prepare


def resolve_url(settings: config.ConnectionSettings | None = None,
                password: str | None = None) -> URL:
    """DATABASE_URL, else the given or saved settings (password from the keychain if
    remembered), else the default SQLite file in the app's data folder."""
    if url := config.env_url():
        return url
    settings = settings or config.load() or config.ConnectionSettings()
    if settings.needs_password() and password is None and settings.remember_password:
        password = keychain.get_db_password(settings)
    return settings.url(password)


def open_database(url: str | URL | None = None) -> tuple[Engine, Prepared]:
    url = make_url(url) if url is not None else resolve_url()
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url)
    try:
        prepared = prepare(engine)
    except Exception:
        engine.dispose()
        raise
    return engine, prepared


def get_engine(url: str | URL | None = None) -> Engine:
    return open_database(url)[0]
