"""
Encryption at rest for platform sign-in tokens (specs/token-encryption.md).

`platform_accounts.oauth_token` holds a credential for Xbox, PlayStation or
Nintendo Switch. It is stored as ``ng1:`` + a Fernet token (AES-128-CBC with an
HMAC), so a database dump or a copied volume shows no usable token.

How it fits together:

* `EncryptedText` is a SQLAlchemy column type. Callers keep reading and writing
  ``account.oauth_token`` as a plain string; this module is the only place that
  sees the plain value on its way to and from the database.
* Keys live outside the database: in the ``TOKEN_ENCRYPTION_KEY`` environment
  variable (wins) or in the file named by ``TOKEN_ENCRYPTION_KEY_FILE``. Either
  holds one key, or several (newest first) so keys can be rotated.
* Fail closed: with no usable key a token is never written as plain text.
* A value that cannot be read (lost or wrong key, tampering) loads as
  `UNREADABLE`. It is falsy, so the existing "no token, link again" paths
  already treat the account as "reconnect needed". Nothing is deleted.

Nothing here logs or raises with a key or a token in the message.
"""
from __future__ import annotations

import hashlib
import logging
from functools import lru_cache
from pathlib import Path
from typing import Callable

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import Text, text
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Session
from sqlalchemy.types import TypeDecorator

from config import get_settings

logger = logging.getLogger(__name__)

#: Marks ciphertext, tells it from legacy plain text, and leaves room for a
#: future algorithm ("ng2:").
PREFIX = "ng1:"


class TokenKeyMissing(RuntimeError):
    """No encryption key is configured, so a token cannot be written safely."""


class TokenKeyInvalid(RuntimeError):
    """A configured key is not a valid Fernet key."""


class MigrationVerificationError(RuntimeError):
    """A row did not read back as the value that was written; it was rolled back."""


class _Unreadable:
    """The value of a token that exists but cannot be decrypted. Falsy on purpose."""

    __slots__ = ()

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "UNREADABLE"


UNREADABLE = _Unreadable()


# ── Keys ─────────────────────────────────────────────────────────────────────


def fingerprint(key: str) -> str:
    """A short, non-reversible label for a key: the first 8 hex characters of its SHA-256."""
    return hashlib.sha256(key.encode()).hexdigest()[:8]


class _KeyList(list):
    """The configured keys. Printing or logging it shows fingerprints, never a key."""

    def __repr__(self) -> str:
        return "KeyList(fingerprints=" + repr([fingerprint(k) for k in self]) + ")"

    __str__ = __repr__


def _split_keys(raw: str) -> list[str]:
    """Keys separated by newlines or commas; blank lines and ``#`` comments are skipped."""
    keys: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        keys.extend(part.strip() for part in line.split(",") if part.strip())
    return _KeyList(keys)


def load_keys() -> list[str]:
    """The configured keys, newest first. The env var wins over the key file."""
    settings = get_settings()
    if settings.token_encryption_key and settings.token_encryption_key.strip():
        return _split_keys(settings.token_encryption_key)
    path = settings.token_encryption_key_file
    if path:
        try:
            return _split_keys(Path(path).read_text())
        except OSError:
            return _KeyList()
    return _KeyList()


def fingerprints() -> list[str]:
    """Fingerprints of the configured keys, newest first."""
    return [fingerprint(k) for k in load_keys()]


@lru_cache(maxsize=8)
def _multi(keys: tuple[str, ...]) -> MultiFernet:
    try:
        return MultiFernet([Fernet(k.encode()) for k in keys])
    except (ValueError, TypeError):
        # Never include the key: Fernet's own message could echo it back.
        raise TokenKeyInvalid("A token encryption key is not a valid Fernet key.") from None


def _fernet() -> MultiFernet:
    keys = tuple(load_keys())
    if not keys:
        raise TokenKeyMissing(
            "No token encryption key is configured, so the token was not saved. "
            "Run: next-game up (it creates the key on first run)."
        )
    return _multi(keys)


def ensure_key() -> None:
    """Raise `TokenKeyMissing` or `TokenKeyInvalid` unless a usable key is configured."""
    _fernet()


# ── Encrypt / decrypt ────────────────────────────────────────────────────────


def is_encrypted(value: str) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(plain: str) -> str:
    """Ciphertext for `plain`, under the newest key. Raises rather than store plain text."""
    return PREFIX + _fernet().encrypt(plain.encode()).decode()


def decrypt(value: str):
    """The plain token, or `UNREADABLE`. A value without the marker is legacy plain text."""
    if not is_encrypted(value):
        return value
    try:
        return _fernet().decrypt(value[len(PREFIX):].encode()).decode()
    except (InvalidToken, TokenKeyMissing, TokenKeyInvalid, UnicodeDecodeError):
        return UNREADABLE


class EncryptedText(TypeDecorator):
    """A text column that is encrypted on write and decrypted on read."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect: Dialect):
        if value is None:
            return None
        if value is UNREADABLE:
            # An unreadable token was never decrypted, so it is never re-saved.
            raise ValueError("An unreadable token cannot be written back.")
        return encrypt(value)

    def process_result_value(self, value, dialect: Dialect):
        if value is None:
            return None
        return decrypt(value)


# ── Reporting and migration (raw SQL: these must see the stored form) ────────


def _rows(db: Session) -> list[tuple[int, str]]:
    result = db.execute(
        text("SELECT id, oauth_token FROM platform_accounts WHERE oauth_token IS NOT NULL AND oauth_token <> '' ORDER BY id")
    )
    return [(r[0], r[1]) for r in result]


def count_token_states(db: Session) -> dict:
    """How many stored tokens are encrypted, plain or unreadable, plus the key state.

    Counts only: never a value, never a key.
    """
    rows = _rows(db)
    keys = load_keys()
    try:
        if keys:
            _multi(tuple(keys))
        key_state = "ok" if keys else "missing"
    except TokenKeyInvalid:
        key_state = "invalid"
    counts = {"encrypted": 0, "plain": 0, "unreadable": 0}
    for _id, raw in rows:
        if not is_encrypted(raw):
            counts["plain"] += 1
        elif decrypt(raw) is UNREADABLE:
            counts["unreadable"] += 1
        else:
            counts["encrypted"] += 1
    return {**counts, "key": key_state}


def keys_in_use(db: Session) -> set[str]:
    """Fingerprints of the configured keys that some stored token can be read with."""
    keys = load_keys()
    found: set[str] = set()
    for _id, raw in _rows(db):
        if not is_encrypted(raw):
            continue
        for key in keys:
            try:
                Fernet(key.encode()).decrypt(raw[len(PREFIX):].encode())
            except (InvalidToken, ValueError):
                continue
            found.add(fingerprint(key))
            break
    return found


def _rewrite_row(db: Session, row_id: int, old_raw: str, new_raw: str, expected_plain: str) -> None:
    """Write one row, read it back and compare; roll the row back on any mismatch."""
    db.execute(
        text("UPDATE platform_accounts SET oauth_token = :v WHERE id = :i"),
        {"v": new_raw, "i": row_id},
    )
    stored = db.execute(text("SELECT oauth_token FROM platform_accounts WHERE id = :i"), {"i": row_id}).scalar()
    if stored != new_raw or decrypt(stored) != expected_plain:
        db.rollback()
        raise MigrationVerificationError(f"Account row {row_id} did not read back correctly; it was not changed.")
    db.commit()


def _rewrite_all(db: Session, transform: Callable[[str, str], str | None]) -> dict:
    """Apply `transform(raw, plain)` to every row, one transaction per row.

    `transform` returns the new stored value, or None to leave the row alone.
    Rows that cannot be read are counted and never touched.
    """
    _fernet()  # fail before touching anything when there is no usable key
    changed = skipped = unreadable = 0
    for row_id, raw in _rows(db):
        plain = decrypt(raw)
        if plain is UNREADABLE:
            unreadable += 1
            continue
        new_raw = transform(raw, plain)
        if new_raw is None:
            skipped += 1
            continue
        _rewrite_row(db, row_id, raw, new_raw, plain)
        changed += 1
    return {"changed": changed, "skipped": skipped, "unreadable": unreadable}


def encrypt_plain_tokens(db: Session) -> dict:
    """Encrypt every legacy plain-text token. Idempotent: a second run changes nothing."""
    result = _rewrite_all(db, lambda raw, plain: None if is_encrypted(raw) else encrypt(plain))
    return {"migrated": result["changed"], "already_encrypted": result["skipped"], "unreadable": result["unreadable"]}


def rotate_tokens(db: Session) -> dict:
    """Re-encrypt every readable token under the newest key (and encrypt legacy plain text)."""
    result = _rewrite_all(db, lambda raw, plain: encrypt(plain))
    return {"rotated": result["changed"], "unreadable": result["unreadable"]}
