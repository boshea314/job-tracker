"""Every test runs headless, with a throwaway config folder and an in-memory keychain.

Nothing a test does can reach the real keychain, config folder or database.
"""

import os

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        self.store = {}

    def get_password(self, service, user):
        return self.store.get((service, user))

    def set_password(self, service, user, password):
        self.store[(service, user)] = password

    def delete_password(self, service, user):
        if (service, user) not in self.store:
            raise PasswordDeleteError()
        del self.store[(service, user)]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from jobapp import config
    home = tmp_path / "jobtracker-home"
    monkeypatch.setattr(config, "CONFIG_FILE", home / "config" / "connection.json")
    monkeypatch.setattr(config, "DEFAULT_SQLITE", home / "data" / "jobtracker.db")
    monkeypatch.setattr(config, "LEGACY_DB", home / "legacy" / "jobapp.db")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    old = keyring.get_keyring()
    ring = MemoryKeyring()
    keyring.set_keyring(ring)
    yield ring
    keyring.set_keyring(old)
