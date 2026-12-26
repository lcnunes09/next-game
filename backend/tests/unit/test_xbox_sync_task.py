"""
The Xbox sync under the shared call rules: a stop is reported as a stop, never as
a rejected sign-in, and a capped run keeps what it read (specs/platform-call-safety.md, Phase 3).
"""
import pytest

import platforms
from models import PlatformAccount, PlatformFetchLog
from services import call_policy as cp
from services import sync_messages, xbox
from services.call_guard import CallFailed
from tasks.sync_tasks import run_xbox_sync
from tests.conftest import make_user


def _account(db, user, **kwargs):
    defaults = dict(user_id=user.id, platform=platforms.XBOX, platform_user_id="1000", oauth_token="tok")
    defaults.update(kwargs)
    account = PlatformAccount(**defaults)
    db.add(account)
    db.commit()
    return account


def _title(title_id, **kwargs):
    return xbox.XboxTitle(title_id=title_id, name=f"Game {title_id}", devices=["XboxSeries"], **kwargs)


def _fetch(snapshot=None, raises=None):
    seen = {}

    async def fetch_library(token, fetched_at=None):
        seen["fetched_at"] = fetched_at
        if raises:
            raise raises
        return snapshot, "new-token", None

    return fetch_library, seen


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr("tasks.sync_tasks.record_playtime_snapshot", lambda *a, **k: None)
    monkeypatch.setattr("tasks.sync_tasks.kick_details_enrichment", lambda *a, **k: None)
    monkeypatch.setattr("tasks.sync_tasks.bust_stats_cache", lambda *a, **k: None)
    finished = []
    monkeypatch.setattr("services.call_guard.finish_sync", lambda url, service, ok: finished.append(ok))
    return finished


def test_a_complete_run_records_what_it_read_and_ends_the_rest_steps(db, monkeypatch, _quiet):
    user = make_user(db)
    account = _account(db, user)
    snapshot = {"titles": [_title("1"), _title("2")], "gamertag": "x", "stopped": None, "fetched_ids": ["1", "2"]}
    monkeypatch.setattr(xbox, "fetch_library", _fetch(snapshot)[0])

    result = run_xbox_sync(db, account)

    assert result["imported"] == 2 and "partial" not in result
    assert {r.item_key for r in db.query(PlatformFetchLog).all()} == {"1", "2"}
    assert account.sync_last_error is None
    assert _quiet == [True]


def test_a_capped_run_keeps_its_titles_and_logs_only_what_it_read(db, monkeypatch, _quiet):
    user = make_user(db)
    account = _account(db, user)
    snapshot = {"titles": [_title("1"), _title("2")], "gamertag": None, "stopped": cp.SYNC_CAP, "fetched_ids": ["1"]}
    monkeypatch.setattr(xbox, "fetch_library", _fetch(snapshot)[0])

    result = run_xbox_sync(db, account)

    assert result["imported"] == 2
    assert result["partial"] == cp.SYNC_CAP
    assert {r.item_key for r in db.query(PlatformFetchLog).all()} == {"1"}
    assert account.sync_last_error == sync_messages.XBOX_LIMIT_REACHED
    assert account.sync_last_error not in sync_messages.TOKEN_EXPIRED_MESSAGES
    assert _quiet == []  # an unfinished run does not end the rest steps


def test_the_next_run_is_told_what_was_read_before(db, monkeypatch):
    user = make_user(db)
    account = _account(db, user)
    fetch, seen = _fetch({"titles": [], "gamertag": None, "stopped": None, "fetched_ids": []})
    monkeypatch.setattr(xbox, "fetch_library", fetch)
    from services import fetch_log
    fetch_log.mark_fetched(db, user.id, "xbox", ["7"])
    db.commit()

    run_xbox_sync(db, account)

    assert set(seen["fetched_at"]) == {"7"}


@pytest.mark.parametrize("reason,code,message", [
    (cp.PAUSED, "throttled", sync_messages.XBOX_THROTTLED),
    (cp.THROTTLED, "throttled", sync_messages.XBOX_THROTTLED),
    (cp.BREAKER_OPEN, "throttled", sync_messages.XBOX_THROTTLED),
    (cp.DAILY_CAP, "limit_reached", sync_messages.XBOX_LIMIT_REACHED),
    (cp.SYNC_CAP, "limit_reached", sync_messages.XBOX_LIMIT_REACHED),
    (cp.REDIS_UNAVAILABLE, "unavailable", sync_messages.XBOX_UNAVAILABLE),
])
def test_a_stop_before_any_data_is_a_stop_not_a_sign_in_failure(db, monkeypatch, reason, code, message):
    user = make_user(db)
    account = _account(db, user)
    monkeypatch.setattr(xbox, "fetch_library", _fetch(raises=cp.CallBlocked("xbox", reason))[0])

    assert run_xbox_sync(db, account) == {"error": code}
    assert account.sync_last_error == message
    assert message not in sync_messages.TOKEN_EXPIRED_MESSAGES


def test_server_errors_are_not_a_sign_in_failure(db, monkeypatch):
    user = make_user(db)
    account = _account(db, user)
    monkeypatch.setattr(xbox, "fetch_library", _fetch(raises=CallFailed("xbox", "server_error", 503))[0])

    assert run_xbox_sync(db, account) == {"error": "unavailable"}
    assert account.sync_last_error not in sync_messages.TOKEN_EXPIRED_MESSAGES


def test_a_rejected_sign_in_is_the_only_thing_that_reads_as_expired(db, monkeypatch):
    user = make_user(db)
    account = _account(db, user)
    monkeypatch.setattr(xbox, "fetch_library", _fetch(raises=xbox.XboxAuthExpired(sync_messages.XBOX_AUTH_EXPIRED))[0])

    assert run_xbox_sync(db, account) == {"error": "auth_expired"}
    assert account.sync_last_error in sync_messages.TOKEN_EXPIRED_MESSAGES


def test_a_failed_call_is_logged_as_failed_not_as_a_missing_redis(db, monkeypatch, caplog):
    user = make_user(db)
    account = _account(db, user)
    monkeypatch.setattr(xbox, "fetch_library", _fetch(raises=CallFailed("xbox", "server_error", 503))[0])
    with caplog.at_level("WARNING"):
        run_xbox_sync(db, account)
    assert "redis_unavailable" not in caplog.text
    assert xbox.STOPPED_FAILED in caplog.text
