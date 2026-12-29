"""Daily Xbox and PlayStation syncs (specs/year-wrap-up-truthful-data.md): queued
only when they are safe and useful, never during the quiet hours."""
from datetime import datetime, timedelta, timezone

import pytest

import platforms
from models import PlatformAccount
from services import scheduled_syncs, sync_state
from tests.conftest import make_user

MORNING = datetime(2026, 3, 4, 7, 15, tzinfo=timezone.utc)
QUIET = datetime(2026, 3, 4, 3, 0, tzinfo=timezone.utc)


def _account(db, user, platform, **fields):
    account = PlatformAccount(user_id=user.id, platform=platform, platform_user_id=f"{platform}-{user.id}",
                              oauth_token=fields.pop("oauth_token", "token"), **fields)
    db.add(account)
    db.commit()
    return account


@pytest.fixture
def queued():
    calls = []
    return calls, lambda user_id: calls.append(user_id)


@pytest.fixture(autouse=True)
def psn_room(monkeypatch):
    monkeypatch.setattr("services.unlock_backfill.psn_has_headroom", lambda: True)


def test_a_linked_xbox_account_is_queued_and_marked_queued(db, queued):
    calls, enqueue = queued
    user = make_user(db)
    account = _account(db, user, platforms.XBOX)

    result = scheduled_syncs.queue_daily(db, platforms.XBOX, MORNING, enqueue)

    assert calls == [user.id]
    assert result == {"queued": 1, "skipped": {}}
    db.refresh(account)
    assert account.sync_queued_at is not None


def test_nothing_is_queued_in_the_quiet_hours(db, queued):
    calls, enqueue = queued
    _account(db, make_user(db), platforms.XBOX)
    result = scheduled_syncs.queue_daily(db, platforms.XBOX, QUIET, enqueue)
    assert calls == [] and result["skipped"] == {"quiet_hours": 1}


def test_an_account_with_no_token_or_a_running_sync_is_skipped(db, queued):
    calls, enqueue = queued
    _account(db, make_user(db, steam_id="76561198000000001"), platforms.XBOX, oauth_token=None)
    running = _account(db, make_user(db, steam_id="76561198000000002", name="B"), platforms.XBOX)
    running.sync_started_at = MORNING.replace(tzinfo=None)
    db.commit()

    result = scheduled_syncs.queue_daily(db, platforms.XBOX, MORNING, enqueue)

    assert calls == []
    assert result["skipped"] == {"no_token": 1, "already_syncing": 1}


def test_an_unreadable_saved_sign_in_is_skipped():
    from types import SimpleNamespace
    from services import token_crypto
    account = SimpleNamespace(oauth_token=token_crypto.UNREADABLE, platform=platforms.XBOX,
                              sync_started_at=None, sync_queued_at=None)
    assert scheduled_syncs._skip_reason(account, MORNING) == "token_unreadable"


def test_an_account_a_person_already_queued_is_not_queued_twice(db, queued):
    calls, enqueue = queued
    account = _account(db, make_user(db), platforms.XBOX)
    assert sync_state.try_queue(db, account, MORNING)
    result = scheduled_syncs.queue_daily(db, platforms.XBOX, MORNING, enqueue)
    assert calls == [] and result["skipped"] == {"already_queued": 1}


def test_playstation_waits_while_its_request_budget_is_busy(db, queued, monkeypatch):
    calls, enqueue = queued
    _account(db, make_user(db), platforms.PLAYSTATION)
    monkeypatch.setattr("services.unlock_backfill.psn_has_headroom", lambda: False)
    result = scheduled_syncs.queue_daily(db, platforms.PLAYSTATION, MORNING, enqueue)
    assert calls == [] and result["skipped"] == {"psn_budget_busy": 1}


def test_playstation_is_skipped_quietly_once_its_sign_in_has_expired(db, queued):
    calls, enqueue = queued
    account = _account(db, make_user(db), platforms.PLAYSTATION,
                       oauth_expires_at=(MORNING - timedelta(days=1)).replace(tzinfo=None))
    result = scheduled_syncs.queue_daily(db, platforms.PLAYSTATION, MORNING, enqueue)
    assert calls == [] and result["skipped"] == {"sign_in_expired": 1}
    db.refresh(account)
    assert account.sync_last_error is None and account.sync_queued_at is None


def test_playstation_with_a_valid_sign_in_is_queued(db, queued):
    calls, enqueue = queued
    user = make_user(db)
    _account(db, user, platforms.PLAYSTATION, oauth_expires_at=(MORNING + timedelta(days=3)).replace(tzinfo=None))
    assert scheduled_syncs.queue_daily(db, platforms.PLAYSTATION, MORNING, enqueue)["queued"] == 1
    assert calls == [user.id]


def test_a_broker_failure_releases_the_queue_mark_and_does_not_raise(db):
    user = make_user(db)
    account = _account(db, user, platforms.XBOX)

    def broken(user_id):
        raise RuntimeError("broker down")

    result = scheduled_syncs.queue_daily(db, platforms.XBOX, MORNING, broken)

    assert result == {"queued": 0, "skipped": {"queue_failed": 1}}
    db.refresh(account)
    assert account.sync_queued_at is None


def test_only_xbox_and_playstation_can_be_scheduled(db, queued):
    _, enqueue = queued
    with pytest.raises(ValueError):
        scheduled_syncs.queue_daily(db, platforms.SWITCH, MORNING, enqueue)


def test_the_daily_syncs_are_scheduled_after_the_quiet_hours_and_apart():
    from services import unlock_backfill
    from tasks.celery_app import DAILY_SYNC_TIMES_UTC, celery_app
    schedule = celery_app.conf.beat_schedule
    for name, platform in (("sync-xbox-daily", platforms.XBOX), ("sync-playstation-daily", platforms.PLAYSTATION)):
        assert schedule[name]["task"] == "tasks.sync_tasks.scheduled_platform_sync_task"
        assert schedule[name]["args"] == [platform]
        hour, _ = DAILY_SYNC_TIMES_UTC[platform]
        assert not unlock_backfill.QUIET_START <= hour < unlock_backfill.QUIET_END
    assert DAILY_SYNC_TIMES_UTC["xbox"] != DAILY_SYNC_TIMES_UTC["playstation"]


# ── review additions: off switch, dead sign-ins, edges, outcomes ─────────────

def test_a_sign_in_that_already_failed_is_not_retried_every_day(db, queued):
    from services import sync_messages
    calls, enqueue = queued
    _account(db, make_user(db), platforms.XBOX, sync_last_error=sync_messages.XBOX_AUTH_EXPIRED,
             sync_outcome="sign_in_failed")
    result = scheduled_syncs.queue_daily(db, platforms.XBOX, MORNING, enqueue)
    assert calls == [] and result["skipped"] == {"sign_in_failed": 1}


def test_a_stale_running_claim_is_queued_but_a_fresh_one_is_not(db, queued):
    calls, enqueue = queued
    stale = _account(db, make_user(db, steam_id="76561198000000001"), platforms.XBOX)
    stale.sync_started_at = (MORNING - timedelta(days=2)).replace(tzinfo=None)
    fresh = _account(db, make_user(db, steam_id="76561198000000002", name="B"), platforms.XBOX)
    fresh.sync_started_at = (MORNING - timedelta(minutes=2)).replace(tzinfo=None)
    db.commit()
    result = scheduled_syncs.queue_daily(db, platforms.XBOX, MORNING, enqueue)
    assert result == {"queued": 1, "skipped": {"already_syncing": 1}}
    assert calls == [stale.user_id]


@pytest.mark.parametrize("hour,minute,allowed", [(0, 59, True), (1, 0, False), (5, 59, False), (6, 0, True)])
def test_the_quiet_hours_start_at_01_00_and_end_at_06_00(db, queued, hour, minute, allowed):
    calls, enqueue = queued
    _account(db, make_user(db), platforms.XBOX)
    scheduled_syncs.queue_daily(db, platforms.XBOX, datetime(2026, 3, 4, hour, minute, tzinfo=timezone.utc), enqueue)
    assert bool(calls) is allowed


def test_a_broker_failure_on_the_first_account_does_not_stop_the_second(db):
    first = _account(db, make_user(db, steam_id="76561198000000001"), platforms.XBOX)
    second = _account(db, make_user(db, steam_id="76561198000000002", name="B"), platforms.XBOX)
    seen = []

    def flaky(user_id):
        seen.append(user_id)
        if user_id == first.user_id:
            raise RuntimeError("broker down")

    result = scheduled_syncs.queue_daily(db, platforms.XBOX, MORNING, flaky)

    assert result == {"queued": 1, "skipped": {"queue_failed": 1}}
    assert sorted(seen) == sorted([first.user_id, second.user_id])


def test_playstation_without_a_known_expiry_is_queued(db, queued):
    calls, enqueue = queued
    _account(db, make_user(db), platforms.PLAYSTATION)
    assert scheduled_syncs.queue_daily(db, platforms.PLAYSTATION, MORNING, enqueue)["queued"] == 1


class _Redis:
    def __init__(self):
        self.data = {}

    def set(self, key, value, ex=None):
        self.data[key] = value

    def get(self, key):
        return self.data.get(key)


@pytest.fixture
def redis(monkeypatch):
    fake = _Redis()
    monkeypatch.setattr(scheduled_syncs, "safe_redis_from_url", lambda url: fake)
    return fake


def test_run_scheduled_queues_the_platforms_sync_and_remembers_the_outcome(db, redis):
    user = make_user(db)
    _account(db, user, platforms.XBOX)
    sent = []
    tasks = {platforms.XBOX: sent.append, platforms.PLAYSTATION: lambda user_id: None}

    result = scheduled_syncs.run_scheduled(db, platforms.XBOX, MORNING, tasks, enabled=True)

    assert result == {"queued": 1, "skipped": {}} and sent == [user.id]
    assert scheduled_syncs.last_outcomes()[platforms.XBOX]["queued"] == 1
    assert scheduled_syncs.last_outcomes()[platforms.PLAYSTATION] is None


def test_run_scheduled_does_nothing_when_the_switch_is_off_and_says_so(db, redis):
    user = make_user(db)
    _account(db, user, platforms.XBOX)
    sent = []

    result = scheduled_syncs.run_scheduled(db, platforms.XBOX, MORNING, {platforms.XBOX: sent.append}, enabled=False)

    assert result == {"queued": 0, "skipped": {"switched_off": 1}} and sent == []
    assert scheduled_syncs.last_outcomes()[platforms.XBOX]["skipped"] == {"switched_off": 1}


def test_a_missing_redis_never_breaks_the_run(db, monkeypatch):
    monkeypatch.setattr(scheduled_syncs, "safe_redis_from_url", lambda url: None)
    _account(db, make_user(db), platforms.XBOX)
    result = scheduled_syncs.run_scheduled(db, platforms.XBOX, MORNING, {platforms.XBOX: lambda u: None}, enabled=True)
    assert result["queued"] == 1
    assert scheduled_syncs.last_outcomes() == {platforms.XBOX: None, platforms.PLAYSTATION: None}
