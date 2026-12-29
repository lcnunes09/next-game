"""The stored sync outcome (specs/platform-call-safety.md, Phase 2b): only sign_in_failed means "sign in again"."""
from datetime import datetime, timezone

import pytest

import platforms
from models import PlatformAccount
from services import call_policy, scheduled_syncs, sync_messages, sync_state, token_crypto
from tests.conftest import make_user

NOW = datetime(2026, 12, 29, 7, 15, tzinfo=timezone.utc)


def _account(db, outcome=None, message=None, platform=platforms.XBOX):
    user = make_user(db)
    account = sync_state.ensure_account(db, user, platform, "id-1")
    account.oauth_token = "token"
    sync_state.record_result(account, outcome, message) if outcome else None
    db.commit()
    return account


def test_record_result_stores_the_outcome_with_its_message(db):
    account = _account(db)
    sync_state.record_result(account, sync_state.THROTTLED, "slow down")
    assert (account.sync_outcome, account.sync_last_error) == ("throttled", "slow down")


def test_an_ok_result_clears_the_message(db):
    account = _account(db, sync_state.ERROR, "boom")
    sync_state.record_result(account, sync_state.OK)
    assert (account.sync_outcome, account.sync_last_error) == ("ok", None)


def test_an_unknown_outcome_is_refused(db):
    with pytest.raises(ValueError):
        sync_state.record_result(_account(db), "weird", "x")


def test_clear_result_forgets_both(db):
    account = _account(db, sync_state.ERROR, "boom")
    sync_state.clear_result(account)
    assert (account.sync_outcome, account.sync_last_error) == (None, None)


def test_an_error_message_is_stored_sanitised(db):
    account = _account(db)
    sync_state.record_result(account, sync_state.ERROR, "failed https://x.test/p?api_key=SECRET123")
    assert "SECRET123" not in account.sync_last_error


@pytest.mark.parametrize("reason,outcome", [
    (call_policy.SYNC_CAP, "partial"), (call_policy.DAILY_CAP, "partial"),
    (call_policy.PAUSED, "paused"), (call_policy.BREAKER_OPEN, "paused"),
    (call_policy.THROTTLED, "throttled"), (call_policy.FAILED, "error"), (call_policy.REDIS_UNAVAILABLE, "error"),
])
def test_a_stop_maps_to_an_outcome_that_is_never_a_failed_sign_in(reason, outcome):
    assert sync_state.outcome_for_stop(reason) == outcome
    assert sync_state.outcome_for_stop(reason) != sync_state.SIGN_IN_FAILED


def test_record_stop_without_a_reason_is_ok(db):
    account = _account(db, sync_state.ERROR, "boom")
    sync_state.record_stop(account, None, None)
    assert account.sync_outcome == "ok"


def test_an_unreadable_token_is_a_failed_sign_in(db):
    class _NoWrite:
        """A unit stand-in for the session: an unreadable token can never be written back."""

        def commit(self):
            pass

    account = PlatformAccount(platform=platforms.XBOX, platform_user_id="id-1")
    account.oauth_token = token_crypto.UNREADABLE
    assert sync_state.skip_if_token_unreadable(_NoWrite(), account) == {"skipped": "token_unreadable"}
    assert account.sync_outcome == sync_state.SIGN_IN_FAILED
    assert account.sync_last_error == sync_messages.TOKEN_UNREADABLE


def test_the_daily_sync_skips_only_an_account_whose_sign_in_failed(db):
    failed = _account(db, sync_state.SIGN_IN_FAILED, sync_messages.XBOX_AUTH_EXPIRED)
    assert scheduled_syncs._skip_reason(failed, NOW) == "sign_in_failed"


@pytest.mark.parametrize("outcome", ["partial", "throttled", "paused", "error", "ok"])
def test_the_daily_sync_keeps_going_after_any_other_outcome(db, outcome):
    account = _account(db, outcome, "some message" if outcome != "ok" else None)
    assert scheduled_syncs._skip_reason(account, NOW) != "sign_in_failed"


def test_the_message_wording_does_not_decide(db):
    account = _account(db, sync_state.THROTTLED, sync_messages.XBOX_AUTH_EXPIRED)
    assert scheduled_syncs._skip_reason(account, NOW) != "sign_in_failed"
