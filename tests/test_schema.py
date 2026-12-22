"""Database setup: create, adopt, upgrade, or refuse without changing anything."""

import json

import keyring
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError
from sqlalchemy import create_engine, inspect, text

from jobapp import config, keychain
from jobapp.db import open_database, resolve_url
from jobapp.models import Base
from jobapp.schema import (NotThisAppsDatabase, _config, check, head_revision, prepare)


def sqlite(tmp_path, name="t.db"):
    return f"sqlite:///{(tmp_path / name).as_posix()}"


def tables(engine):
    return set(inspect(engine).get_table_names())


def version(engine):
    with engine.connect() as c:
        return MigrationContext.configure(c).get_current_revision()


def at_revision(url, rev):
    """A database built by an older version of the app."""
    from alembic import command
    engine = create_engine(url)
    with engine.begin() as conn:
        command.upgrade(_config(conn), rev)
    return engine


def test_empty_database_gets_every_table(tmp_path):
    engine, prepared = open_database(sqlite(tmp_path))
    assert prepared.action == "created" and prepared.backup is None
    assert set(Base.metadata.tables) <= tables(engine)
    assert version(engine) == head_revision()
    assert "tracking_template" in inspect(engine).get_view_names()
    assert open_database(sqlite(tmp_path))[1].action == "ready"


def test_models_and_migrations_match(tmp_path):
    engine, _ = open_database(sqlite(tmp_path))
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_older_version_is_backed_up_then_upgraded(tmp_path):
    engine = at_revision(sqlite(tmp_path), "0001")
    with engine.begin() as c:
        c.execute(text("INSERT INTO settings (key, value) VALUES ('k', 'v')"))
    prepared = prepare(engine)
    assert prepared.action == "upgraded" and prepared.backup.exists()
    assert {"facts", "profile", "stock_sentences"} <= tables(engine)
    with engine.connect() as c:
        assert c.execute(text("SELECT value FROM settings")).scalar() == "v"


def test_database_from_before_versioning_is_adopted(tmp_path):
    """Milestone 1-2 databases have the tables but no version record."""
    engine = at_revision(sqlite(tmp_path), "0001")
    with engine.begin() as c:
        c.execute(text("DROP TABLE alembic_version"))
        c.execute(text("INSERT INTO applications (company, status, missing_from_sheet, "
                       "created_at, updated_at) VALUES ('Acme', 'Ghosted', FALSE, "
                       "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"))
    prepared = prepare(engine)
    assert prepared.action == "adopted" and prepared.backup.exists()
    assert version(engine) == head_revision()
    with engine.connect() as c:
        assert c.execute(text("SELECT company FROM applications")).scalar() == "Acme"


def test_old_database_without_edited_column_is_adopted(tmp_path):
    engine = at_revision(sqlite(tmp_path), "0001")
    with engine.begin() as c:
        c.execute(text("DROP TABLE alembic_version"))
        c.execute(text("DROP VIEW tracking_template"))
        c.execute(text("ALTER TABLE applications DROP COLUMN edited_in_app"))
        c.execute(text("CREATE VIEW tracking_template AS SELECT company FROM applications"))
    assert prepare(engine).action == "adopted"
    assert "edited_in_app" in {c["name"] for c in inspect(engine).get_columns("applications")}


@pytest.mark.parametrize("setup,message", [
    (["CREATE TABLE customers (id INTEGER PRIMARY KEY)"], "aren't Job Tracker's"),
    (["CREATE TABLE applications (id INTEGER PRIMARY KEY, company TEXT)"], "not all of them"),
])
def test_other_databases_are_refused_and_untouched(tmp_path, setup, message):
    engine = create_engine(sqlite(tmp_path))
    with engine.begin() as c:
        for sql in setup:
            c.execute(text(sql))
    before = tables(engine)
    with pytest.raises(NotThisAppsDatabase, match=message):
        open_database(sqlite(tmp_path))
    assert tables(engine) == before
    assert not list(tmp_path.glob("*.backup-*"))


def test_app_tables_beside_other_tables_are_refused(tmp_path):
    engine, _ = open_database(sqlite(tmp_path))
    with engine.begin() as c:
        c.execute(text("CREATE TABLE invoices (id INTEGER PRIMARY KEY)"))
    with pytest.raises(NotThisAppsDatabase, match="invoices"):
        check(engine)


def test_newer_version_is_refused(tmp_path):
    engine, _ = open_database(sqlite(tmp_path))
    with engine.begin() as c:
        c.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    with pytest.raises(NotThisAppsDatabase, match="newer version"):
        prepare(engine)


# ---------- connection settings ----------

def test_saved_settings_never_hold_a_password(tmp_path):
    s = config.ConnectionSettings(kind="postgresql", host="db.example", database="jobs",
                                  username="alex", remember_password=True)
    path = tmp_path / "connection.json"
    config.save(s, path)
    saved = path.read_text()
    assert "password" not in json.loads(saved) and "hunter2" not in saved
    assert config.load(path) == s
    url = s.url("hunter2")
    assert url.password == "hunter2" and "hunter2" not in url.render_as_string()
    assert "hunter2" not in s.label() and "hunter2" not in s.keyring_account()


def test_database_url_overrides_saved_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", sqlite(tmp_path, "env.db"))
    assert resolve_url().database.endswith("env.db")
    monkeypatch.delenv("DATABASE_URL")
    s = config.ConnectionSettings(sqlite_path=str(tmp_path / "mine.db"))
    assert resolve_url(s).database.endswith("mine.db")


def test_legacy_database_is_moved_not_deleted(tmp_path):
    legacy = tmp_path / "data" / "jobapp.db"
    legacy.parent.mkdir()
    legacy.write_bytes(b"x")
    dest = config.move_legacy_db(tmp_path / "app" / "jobtracker.db", legacy)
    assert dest.read_bytes() == b"x" and not legacy.exists()
    assert (legacy.parent / "jobapp.db.moved-to-app-folder").exists()


# ---------- keychain ----------

class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        self.store = {}

    def get_password(self, service, user):
        return self.store.get((service, user))

    def set_password(self, service, user, password):
        self.store[(service, user)] = password

    def delete_password(self, service, user):
        from keyring.errors import PasswordDeleteError
        if (service, user) not in self.store:
            raise PasswordDeleteError()
        del self.store[(service, user)]


class BrokenKeyring(MemoryKeyring):
    def get_password(self, service, user):
        raise KeyringError("backend down")

    def set_password(self, service, user, password):
        raise KeyringError("backend down")


@pytest.fixture
def memory_keyring():
    old = keyring.get_keyring()
    ring = MemoryKeyring()
    keyring.set_keyring(ring)
    yield ring
    keyring.set_keyring(old)


def test_api_key_lives_only_in_the_keychain(memory_keyring, tmp_path):
    key = "sk-ant-test-0000"
    assert not keychain.has_api_key()
    keychain.set_api_key(key)
    assert keychain.get_api_key() == key and keychain.has_api_key()
    assert list(memory_keyring.store) == [(config.APP_NAME, keychain.API_KEY_ACCOUNT)]
    keychain.delete_api_key()
    assert not keychain.has_api_key()
    keychain.delete_api_key()  # deleting twice is fine


def test_api_key_must_look_like_one(memory_keyring):
    with pytest.raises(ValueError):
        keychain.set_api_key("my-password")
    assert memory_keyring.store == {}


def test_db_password_is_saved_per_connection(memory_keyring):
    a = config.ConnectionSettings(kind="postgresql", host="h", database="a", username="u")
    b = config.ConnectionSettings(kind="postgresql", host="h", database="b", username="u")
    keychain.set_db_password(a, "pw-a")
    assert keychain.get_db_password(a) == "pw-a" and keychain.get_db_password(b) is None


def test_broken_keychain_says_so_without_the_secret():
    old = keyring.get_keyring()
    keyring.set_keyring(BrokenKeyring())
    try:
        with pytest.raises(keychain.KeychainUnavailable) as err:
            keychain.set_api_key("sk-ant-secret-1234")
        assert "sk-ant" not in str(err.value) and err.value.__cause__ is None
        assert not keychain.has_api_key()
    finally:
        keyring.set_keyring(old)
