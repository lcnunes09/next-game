"""
Sync claims must not outlive the process that made them.

A Steam sync runs inside the backend (or a Celery worker). Rebuilding or
restarting that container kills the sync without running its cleanup, so the
claim on the account row stays behind and the Library page shows "Syncing"
with a frozen counter. A running sync refreshes its claim (a heartbeat), which
lets a short window recognise an abandoned one quickly.
"""
from datetime import datetime, timedelta, timezone

import platforms
from services import sync_state
from tests.conftest import make_user, steam_account

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _claimed(db, age: timedelta):
    make_user(db)
    account = steam_account(db)
    account.sync_started_at = NOW - age
    db.commit()
    return account


def test_a_steam_claim_with_no_recent_heartbeat_is_abandoned(db):
    account = _claimed(db, sync_state.STEAM_STALE_AFTER + timedelta(minutes=1))

    assert sync_state.is_stale(account, NOW)


def test_a_steam_claim_with_a_recent_heartbeat_is_still_running(db):
    account = _claimed(db, sync_state.STEAM_STALE_AFTER - timedelta(minutes=1))

    assert not sync_state.is_stale(account, NOW)


def test_other_platforms_keep_the_long_window(db):
    """Their syncs do not heartbeat, so a short window would cut them off."""
    account = _claimed(db, timedelta(minutes=30))
    account.platform = platforms.XBOX

    assert not sync_state.is_stale(account, NOW)
    account.sync_started_at = NOW - sync_state.STALE_SYNC_MAX_AGE - timedelta(minutes=1)
    assert sync_state.is_stale(account, NOW)


def test_a_heartbeat_refreshes_the_claim(db):
    account = _claimed(db, sync_state.STEAM_STALE_AFTER + timedelta(minutes=5))

    sync_state.heartbeat(account, NOW)

    assert not sync_state.is_stale(account, NOW)
