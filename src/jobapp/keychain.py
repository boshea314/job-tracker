"""The user's own secrets, kept only in the system keychain.

Two kinds: their database password and their Claude API key. Nothing here writes a secret
to a file, the database or a log, and no error message includes one. The app ships with
no key or password of its own.
"""

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from .config import APP_NAME, ConnectionSettings

API_KEY_ACCOUNT = "claude-api-key"


class KeychainUnavailable(Exception):
    """The system keychain can't be used. The secret was not saved anywhere."""


def _get(account: str) -> str | None:
    try:
        return keyring.get_password(APP_NAME, account)
    except KeyringError:
        raise KeychainUnavailable("The system keychain isn't available.") from None


def _set(account: str, secret: str) -> None:
    if not secret:
        raise ValueError("Nothing to save.")
    try:
        keyring.set_password(APP_NAME, account, secret)
    except KeyringError:
        raise KeychainUnavailable(
            "The system keychain isn't available, so this wasn't saved.") from None


def _delete(account: str) -> None:
    try:
        keyring.delete_password(APP_NAME, account)
    except PasswordDeleteError:
        pass  # nothing saved
    except KeyringError:
        raise KeychainUnavailable("The system keychain isn't available.") from None


def get_db_password(settings: ConnectionSettings) -> str | None:
    return _get(settings.keyring_account())


def set_db_password(settings: ConnectionSettings, password: str) -> None:
    _set(settings.keyring_account(), password)


def delete_db_password(settings: ConnectionSettings) -> None:
    _delete(settings.keyring_account())


def get_api_key() -> str | None:
    return _get(API_KEY_ACCOUNT)


def set_api_key(key: str) -> None:
    key = key.strip()
    if not key.startswith("sk-ant-"):
        raise ValueError("That doesn't look like a Claude API key (they start with sk-ant-).")
    _set(API_KEY_ACCOUNT, key)


def delete_api_key() -> None:
    _delete(API_KEY_ACCOUNT)


def has_api_key() -> bool:
    try:
        return bool(get_api_key())
    except KeychainUnavailable:
        return False
