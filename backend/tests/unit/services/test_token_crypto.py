"""
Encryption of stored platform tokens (specs/token-encryption.md, Phase 1).

The tests never use a real key or token: keys are generated per test and the
"tokens" are made-up strings shaped like each platform's real value.
"""
import json

import pytest
from cryptography.fernet import Fernet
from hypothesis import given, strategies as st
from sqlalchemy import text

import platforms
from config import get_settings
from models import PlatformAccount
from services import sync_state, token_crypto
from tests.conftest import make_user

XBOX_TOKEN = json.dumps({"token_type": "bearer", "refresh_token": "made-up-refresh", "scope": "x"})
PSN_TOKEN = "made-up-npsso-value-0123456789"
SWITCH_TOKEN = "made-up-session-token.eyJhIjoxfQ"


def _new_key() -> str:
    return Fernet.generate_key().decode()


@pytest.fixture
def use_keys(monkeypatch, tmp_path):
    """Point the app at the given keys (env var) or key file, then reload settings."""

    def apply(*keys: str, file: bool = False):
        monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
        monkeypatch.delenv("TOKEN_ENCRYPTION_KEY_FILE", raising=False)
        if file:
            path = tmp_path / "token-key"
            path.write_text("\n".join(keys) + "\n")
            monkeypatch.setenv("TOKEN_ENCRYPTION_KEY_FILE", str(path))
        elif keys:
            monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", ",".join(keys))
        get_settings.cache_clear()

    yield apply
    get_settings.cache_clear()


def _raw_token(db, account_id: int):
    """The column exactly as stored, bypassing the encrypting column type."""
    return db.execute(
        text("SELECT oauth_token FROM platform_accounts WHERE id = :i"), {"i": account_id}
    ).scalar()


def _store_raw(db, account_id: int, value):
    db.execute(
        text("UPDATE platform_accounts SET oauth_token = :v WHERE id = :i"),
        {"v": value, "i": account_id},
    )
    db.commit()


def _account(db, platform=platforms.PLAYSTATION, token=PSN_TOKEN, user=None, ident="acct-1"):
    user = user or make_user(db)
    account = sync_state.ensure_account(db, user, platform, ident)
    account.oauth_token = token
    db.commit()
    return account


class TestEncryptDecrypt:
    @pytest.mark.parametrize("plain", [XBOX_TOKEN, PSN_TOKEN, SWITCH_TOKEN, "", "ünïcödé 🎮"])
    def test_round_trip_for_every_platform_shape(self, use_keys, plain):
        use_keys(_new_key())
        assert token_crypto.decrypt(token_crypto.encrypt(plain)) == plain

    def test_ciphertext_is_marked_and_hides_the_value(self, use_keys):
        use_keys(_new_key())
        value = token_crypto.encrypt(PSN_TOKEN)
        assert value.startswith("ng1:")
        assert PSN_TOKEN not in value
        assert token_crypto.is_encrypted(value)

    def test_same_plaintext_gives_different_ciphertext(self, use_keys):
        use_keys(_new_key())
        assert token_crypto.encrypt(PSN_TOKEN) != token_crypto.encrypt(PSN_TOKEN)

    def test_tampered_value_is_unreadable(self, use_keys):
        use_keys(_new_key())
        value = token_crypto.encrypt(PSN_TOKEN)
        flipped = value[:-3] + ("AAA" if not value.endswith("AAA") else "BBB")
        assert token_crypto.decrypt(flipped) is token_crypto.UNREADABLE

    def test_wrong_key_is_unreadable(self, use_keys):
        use_keys(_new_key())
        value = token_crypto.encrypt(PSN_TOKEN)
        use_keys(_new_key())
        assert token_crypto.decrypt(value) is token_crypto.UNREADABLE

    def test_no_key_at_all_is_unreadable_for_ciphertext(self, use_keys):
        use_keys(_new_key())
        value = token_crypto.encrypt(PSN_TOKEN)
        use_keys()
        assert token_crypto.decrypt(value) is token_crypto.UNREADABLE

    def test_no_key_refuses_to_write_and_never_stores_plain_text(self, use_keys):
        use_keys()
        with pytest.raises(token_crypto.TokenKeyMissing):
            token_crypto.encrypt(PSN_TOKEN)

    def test_error_messages_never_contain_the_value_or_a_key(self, use_keys):
        key = _new_key()
        use_keys()
        with pytest.raises(token_crypto.TokenKeyMissing) as err:
            token_crypto.encrypt(PSN_TOKEN)
        assert PSN_TOKEN not in str(err.value)
        use_keys("not-a-valid-key-" + key[:8])
        with pytest.raises(token_crypto.TokenKeyInvalid) as err:
            token_crypto.encrypt(PSN_TOKEN)
        assert key[:8] not in str(err.value) and PSN_TOKEN not in str(err.value)

    def test_legacy_plain_value_reads_as_is(self, use_keys):
        use_keys(_new_key())
        assert token_crypto.decrypt(PSN_TOKEN) == PSN_TOKEN
        assert not token_crypto.is_encrypted(PSN_TOKEN)

    def test_unreadable_is_falsy_so_existing_missing_token_checks_apply(self):
        assert not token_crypto.UNREADABLE

    @given(st.text())
    def test_round_trip_for_arbitrary_text(self, plain):
        # Hypothesis re-runs this body, so it sets its own key instead of using a
        # function-scoped fixture.
        keys = (_new_key(),)
        token_crypto._multi.cache_clear()
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("TOKEN_ENCRYPTION_KEY", keys[0])
            get_settings.cache_clear()
            assert token_crypto.decrypt(token_crypto.encrypt(plain)) == plain
        get_settings.cache_clear()


class TestKeys:
    def test_key_file_is_used(self, use_keys):
        key = _new_key()
        use_keys(key, file=True)
        assert token_crypto.decrypt(token_crypto.encrypt(PSN_TOKEN)) == PSN_TOKEN
        assert token_crypto.fingerprints() == [token_crypto.fingerprint(key)]

    def test_env_var_wins_over_the_file(self, use_keys, monkeypatch, tmp_path):
        file_key, env_key = _new_key(), _new_key()
        use_keys(file_key, file=True)
        monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", env_key)
        get_settings.cache_clear()
        assert token_crypto.fingerprints() == [token_crypto.fingerprint(env_key)]

    def test_multi_key_file_decrypts_values_from_an_older_key(self, use_keys):
        old, new = _new_key(), _new_key()
        use_keys(old)
        value = token_crypto.encrypt(PSN_TOKEN)
        use_keys(new, old)
        assert token_crypto.decrypt(value) == PSN_TOKEN
        # New writes use the first (newest) key only.
        fresh = token_crypto.encrypt(PSN_TOKEN)
        use_keys(new)
        assert token_crypto.decrypt(fresh) == PSN_TOKEN

    def test_fingerprint_is_short_and_not_the_key(self):
        key = _new_key()
        fp = token_crypto.fingerprint(key)
        assert len(fp) == 8 and fp not in key and set(fp) <= set("0123456789abcdef")

    def test_blank_lines_and_comments_in_the_file_are_ignored(self, use_keys, monkeypatch, tmp_path):
        key = _new_key()
        path = tmp_path / "k"
        path.write_text(f"\n# note\n{key}\n\n")
        monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
        monkeypatch.setenv("TOKEN_ENCRYPTION_KEY_FILE", str(path))
        get_settings.cache_clear()
        assert token_crypto.fingerprints() == [token_crypto.fingerprint(key)]

    def test_a_missing_key_file_means_no_key(self, use_keys, monkeypatch, tmp_path):
        monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
        monkeypatch.setenv("TOKEN_ENCRYPTION_KEY_FILE", str(tmp_path / "absent"))
        get_settings.cache_clear()
        assert token_crypto.fingerprints() == []

    def test_repr_of_the_loaded_keys_shows_only_fingerprints(self, use_keys):
        key = _new_key()
        use_keys(key)
        assert key not in repr(token_crypto.load_keys())


class TestEncryptedColumn:
    def test_raw_column_holds_ciphertext_and_orm_reads_plain(self, db, use_keys):
        use_keys(_new_key())
        user = make_user(db)
        for platform, token in (
            (platforms.XBOX, XBOX_TOKEN), (platforms.PLAYSTATION, PSN_TOKEN), (platforms.SWITCH, SWITCH_TOKEN),
        ):
            account = _account(db, platform=platform, token=token, user=user, ident=f"id-{platform}")
            raw = _raw_token(db, account.id)
            assert raw.startswith("ng1:") and token not in raw
            db.expire_all()
            assert db.get(PlatformAccount, account.id).oauth_token == token

    def test_none_stays_none(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db, token=None)
        assert _raw_token(db, account.id) is None
        assert db.get(PlatformAccount, account.id).oauth_token is None

    def test_legacy_plain_row_reads_and_new_write_is_encrypted(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db)
        _store_raw(db, account.id, "legacy-plain-npsso")
        db.expire_all()
        loaded = db.get(PlatformAccount, account.id)
        assert loaded.oauth_token == "legacy-plain-npsso"
        loaded.oauth_token = "fresh-npsso"
        db.commit()
        assert _raw_token(db, account.id).startswith("ng1:")

    def test_value_under_another_key_loads_as_unreadable_without_error(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db)
        use_keys(_new_key())
        db.expire_all()
        assert db.get(PlatformAccount, account.id).oauth_token is token_crypto.UNREADABLE

    def test_saving_with_no_key_fails_and_stores_nothing(self, db, use_keys):
        use_keys()
        user = make_user(db)
        account = sync_state.ensure_account(db, user, platforms.PLAYSTATION, "acct-9")
        account.oauth_token = PSN_TOKEN
        with pytest.raises(Exception) as err:
            db.commit()
        assert PSN_TOKEN not in str(err.value)
        db.rollback()
        assert db.execute(text("SELECT count(*) FROM platform_accounts WHERE oauth_token = :t"), {"t": PSN_TOKEN}).scalar() == 0

    def test_an_unreadable_value_is_never_written_back(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db)
        before = _raw_token(db, account.id)
        use_keys(_new_key())
        db.expire_all()
        loaded = db.get(PlatformAccount, account.id)
        loaded.display_name = "renamed"  # an unrelated change must not touch the token
        db.commit()
        assert _raw_token(db, account.id) == before


class TestStartupCheck:
    def test_counts_every_state_without_returning_values(self, db, use_keys):
        use_keys(_new_key())
        user = make_user(db)
        ok = _account(db, user=user, ident="a")
        plain = _account(db, platform=platforms.XBOX, user=user, ident="b")
        _store_raw(db, plain.id, "legacy-plain")
        bad = _account(db, platform=platforms.SWITCH, user=user, ident="c")
        _store_raw(db, bad.id, "ng1:" + Fernet(Fernet.generate_key()).encrypt(b"x").decode())
        counts = token_crypto.count_token_states(db)
        assert counts == {"encrypted": 1, "plain": 1, "unreadable": 1, "key": "ok"}
        assert ok.id  # row exists

    def test_key_missing_is_reported_when_ciphertext_exists(self, db, use_keys):
        use_keys(_new_key())
        _account(db)
        use_keys()
        counts = token_crypto.count_token_states(db)
        assert counts["key"] == "missing" and counts["unreadable"] == 1

    def test_empty_database_is_fine_without_a_key(self, db, use_keys):
        use_keys()
        counts = token_crypto.count_token_states(db)
        assert counts == {"encrypted": 0, "plain": 0, "unreadable": 0, "key": "missing"}


class TestMigration:
    def _seed_plain(self, db, n=3):
        user = make_user(db)
        ids = []
        for i, platform in enumerate((platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH)[:n]):
            acct = _account(db, platform=platform, token=None, user=user, ident=f"id-{i}")
            _store_raw(db, acct.id, f"plain-token-{i}")
            ids.append(acct.id)
        return ids

    def test_encrypts_every_plain_row_and_keeps_the_value(self, db, use_keys):
        use_keys(_new_key())
        ids = self._seed_plain(db)
        result = token_crypto.encrypt_plain_tokens(db)
        assert result["migrated"] == 3
        for i, account_id in enumerate(ids):
            assert _raw_token(db, account_id).startswith("ng1:")
            db.expire_all()
            assert db.get(PlatformAccount, account_id).oauth_token == f"plain-token-{i}"

    def test_second_run_changes_nothing(self, db, use_keys):
        use_keys(_new_key())
        ids = self._seed_plain(db)
        token_crypto.encrypt_plain_tokens(db)
        before = [_raw_token(db, i) for i in ids]
        result = token_crypto.encrypt_plain_tokens(db)
        assert result["migrated"] == 0
        assert [_raw_token(db, i) for i in ids] == before

    def test_interrupted_run_loses_nothing(self, db, use_keys, monkeypatch):
        use_keys(_new_key())
        ids = self._seed_plain(db)
        real = token_crypto.encrypt
        calls = {"n": 0}

        def flaky(value):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated crash")
            return real(value)

        monkeypatch.setattr(token_crypto, "encrypt", flaky)
        with pytest.raises(RuntimeError):
            token_crypto.encrypt_plain_tokens(db)
        monkeypatch.setattr(token_crypto, "encrypt", real)
        db.rollback()
        db.expire_all()
        for i, account_id in enumerate(ids):
            raw = _raw_token(db, account_id)
            assert raw == f"plain-token-{i}" or token_crypto.decrypt(raw) == f"plain-token-{i}"
        # Resuming finishes the job.
        token_crypto.encrypt_plain_tokens(db)
        assert all(_raw_token(db, i).startswith("ng1:") for i in ids)

    def test_a_row_that_does_not_read_back_is_rolled_back_and_reported(self, db, use_keys, monkeypatch):
        use_keys(_new_key())
        ids = self._seed_plain(db, n=1)
        real = token_crypto.decrypt
        monkeypatch.setattr(
            token_crypto, "decrypt", lambda v: "something else" if token_crypto.is_encrypted(v) else real(v)
        )
        with pytest.raises(token_crypto.MigrationVerificationError):
            token_crypto.encrypt_plain_tokens(db)
        monkeypatch.undo()
        assert _raw_token(db, ids[0]) == "plain-token-0"

    def test_refuses_without_a_key_and_changes_nothing(self, db, use_keys):
        use_keys()
        ids = self._seed_plain(db, n=1)
        with pytest.raises(token_crypto.TokenKeyMissing):
            token_crypto.encrypt_plain_tokens(db)
        assert _raw_token(db, ids[0]) == "plain-token-0"

    def test_unreadable_rows_are_left_alone_and_counted(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db)
        before = _raw_token(db, account.id)
        use_keys(_new_key())
        result = token_crypto.encrypt_plain_tokens(db)
        assert result["unreadable"] == 1 and result["migrated"] == 0
        assert _raw_token(db, account.id) == before

    def test_null_and_empty_rows_are_skipped(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db, token=None)
        assert token_crypto.encrypt_plain_tokens(db)["migrated"] == 0
        assert _raw_token(db, account.id) is None


class TestRotation:
    def test_rotation_reencrypts_under_the_new_key_and_keeps_old_readable(self, db, use_keys):
        old, new = _new_key(), _new_key()
        use_keys(old)
        account = _account(db)
        before = _raw_token(db, account.id)
        use_keys(new, old)
        result = token_crypto.rotate_tokens(db)
        assert result["rotated"] == 1
        after = _raw_token(db, account.id)
        assert after != before
        # Readable with the new key alone: the old key is no longer needed for this row.
        use_keys(new)
        db.expire_all()
        assert db.get(PlatformAccount, account.id).oauth_token == PSN_TOKEN

    def test_rotation_also_encrypts_legacy_plain_rows(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db)
        _store_raw(db, account.id, "legacy-plain")
        token_crypto.rotate_tokens(db)
        assert _raw_token(db, account.id).startswith("ng1:")

    def test_rows_the_keys_cannot_read_are_reported_not_destroyed(self, db, use_keys):
        use_keys(_new_key())
        account = _account(db)
        before = _raw_token(db, account.id)
        use_keys(_new_key())
        result = token_crypto.rotate_tokens(db)
        assert result["unreadable"] == 1 and result["rotated"] == 0
        assert _raw_token(db, account.id) == before

    def test_needed_key_fingerprints_tell_which_keys_rows_use(self, db, use_keys):
        old, new = _new_key(), _new_key()
        use_keys(old)
        _account(db)
        use_keys(new, old)
        assert token_crypto.keys_in_use(db) == {token_crypto.fingerprint(old)}
