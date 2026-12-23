"""
Background syncs change the library without anyone touching the library
screen, so they must clear every cache built from it — not only Stats — and a
Redis failure while doing so must never turn a finished sync into a failed one.
"""
from unittest.mock import patch

import platforms
from models import PlatformAccount
from tasks.sync_tasks import run_switch_sync
from tests.conftest import make_user


def _switch_account(db, user):
    account = PlatformAccount(
        user_id=user.id, platform=platforms.SWITCH,
        platform_user_id="na-account-id", oauth_token="fake-session-token",
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def _fake_switch(monkeypatch):
    monkeypatch.setattr("services.nintendo.fetch_library", lambda t, n: {"titles": [], "device_count": 1})
    monkeypatch.setattr("services.nintendo_sync.import_library", lambda d, u, t: {"imported": 0})


def test_a_switch_sync_clears_discover_and_continue_playing_too(db, monkeypatch):
    user = make_user(db)
    account = _switch_account(db, user)
    _fake_switch(monkeypatch)

    with (
        patch("api.stats._invalidate") as stats,
        patch("api.recommendations.invalidate_discover_batches") as discover,
        patch("api.recommendations.invalidate_continue_playing_batch") as playing,
    ):
        run_switch_sync(db, account)

    stats.assert_called_once_with(user.id)
    discover.assert_called_once_with(user.id)
    playing.assert_called_once_with(user.id)


def test_a_cache_failure_does_not_fail_the_sync(db, monkeypatch):
    user = make_user(db)
    account = _switch_account(db, user)
    _fake_switch(monkeypatch)

    with (
        patch("api.stats._invalidate", side_effect=RuntimeError("redis down")),
        patch("api.recommendations.invalidate_discover_batches", side_effect=RuntimeError("redis down")),
        patch("api.recommendations.invalidate_continue_playing_batch", side_effect=RuntimeError("redis down")),
    ):
        result = run_switch_sync(db, account)

    assert "error" not in result
    assert account.sync_started_at is None


def test_a_playstation_sync_clears_every_cache_even_when_it_fails(db, monkeypatch):
    from tasks.sync_tasks import run_psn_sync

    user = make_user(db)
    account = PlatformAccount(
        user_id=user.id, platform=platforms.PLAYSTATION,
        platform_user_id="psn-id", oauth_token="fake-npsso",
    )
    db.add(account)
    db.commit()
    monkeypatch.setattr("services.psn.fetch_library", lambda token: (_ for _ in ()).throw(RuntimeError("psn down")))

    with patch("services.library_cache.library_changed") as changed:
        result = run_psn_sync(db, account)

    assert result == {"error": "sync_failed"}
    changed.assert_called_once_with(user.id)


def test_the_shared_background_hook_clears_every_cache():
    """Steam and Xbox run inside Celery tasks the test stub makes unreachable;
    both finish through this function."""
    from tasks.sync_tasks import bust_stats_cache

    with (
        patch("api.stats._invalidate") as stats,
        patch("api.recommendations.invalidate_discover_batches") as discover,
        patch("api.recommendations.invalidate_continue_playing_batch") as playing,
    ):
        bust_stats_cache(4)

    stats.assert_called_once_with(4)
    discover.assert_called_once_with(4)
    playing.assert_called_once_with(4)
