"""The commands `next-game` runs inside the backend container (services/token_cli.py)."""
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

import platforms
from tests.conftest import reload_token_settings
from services import sync_state, token_cli, token_crypto
from tests.conftest import make_user


def _new_key() -> str:
    return Fernet.generate_key().decode()


@pytest.fixture
def use_keys(monkeypatch):
    def apply(*keys: str):
        monkeypatch.delenv("TOKEN_ENCRYPTION_KEY_FILE", raising=False)
        monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", ",".join(keys))
        reload_token_settings()

    yield apply
    reload_token_settings()


def _seed(db, token="made-up-npsso"):
    user = make_user(db)
    account = sync_state.ensure_account(db, user, platforms.PLAYSTATION, "abc123")
    account.oauth_token = token
    db.commit()
    return account


def _output(code_and_lines):
    code, lines = code_and_lines
    return code, dict(line.split(": ", 1) for line in lines if ": " in line)


def test_status_lists_fingerprints_and_counts_without_secrets(db, use_keys):
    key = _new_key()
    use_keys(key)
    _seed(db)

    code, out = _output(token_cli.run(["status"], db))

    assert code == 0
    assert out["keys"] == token_crypto.fingerprint(key)
    assert out["encrypted"] == "1" and out["plain"] == "0" and out["unreadable"] == "0"
    assert out["key"] == "ok"
    assert key not in str(out) and "made-up-npsso" not in str(out)


def test_encrypt_migrates_plain_rows_and_reports_counts(db, use_keys):
    use_keys(_new_key())
    account = _seed(db)
    db.execute(text("UPDATE platform_accounts SET oauth_token = 'legacy-plain' WHERE id = :i"), {"i": account.id})
    db.commit()

    code, out = _output(token_cli.run(["encrypt"], db))

    assert code == 0 and out["migrated"] == "1"
    assert _output(token_cli.run(["encrypt"], db))[1]["migrated"] == "0"


def test_encrypt_without_a_key_fails_and_says_why(db, use_keys, monkeypatch):
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    reload_token_settings()
    code, lines = token_cli.run(["encrypt"], db)
    assert code == 1
    assert any("key" in line.lower() for line in lines)


def test_rotate_reencrypts_under_the_first_key(db, use_keys):
    old, new = _new_key(), _new_key()
    use_keys(old)
    _seed(db)
    use_keys(new, old)

    code, out = _output(token_cli.run(["rotate"], db))

    assert code == 0 and out["rotated"] == "1"
    assert token_cli.run(["in-use"], db) == (0, [token_crypto.fingerprint(new)])


def test_in_use_lists_only_keys_some_row_needs(db, use_keys):
    old, new = _new_key(), _new_key()
    use_keys(old)
    _seed(db)
    use_keys(new, old)
    assert token_cli.run(["in-use"], db) == (0, [token_crypto.fingerprint(old)])


def test_unknown_command_is_a_usage_error(db):
    code, lines = token_cli.run(["nope"], db)
    assert code == 2 and "usage" in lines[0].lower()
