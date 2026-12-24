"""The scheduler tick for the unlock-date fetch (specs/playtime-snapshots.md,
Phase 4): it only does work for a user who started it, and is on the schedule."""
import pytest

import platforms
from services import unlock_backfill
from tasks import sync_tasks
from tasks.celery_app import celery_app
from tests.conftest import make_user


def test_the_tick_is_on_the_schedule():
    entry = celery_app.conf.beat_schedule["unlock-date-backfill-tick"]
    assert entry["task"] == "tasks.sync_tasks.backfill_unlock_dates_task"


@pytest.mark.asyncio
async def test_only_users_who_started_it_are_worked_on(db, monkeypatch):
    started = make_user(db, steam_id="76561198000000001")
    make_user(db, steam_id="76561198000000002", name="Idle")
    unlock_backfill.start(db, started)
    seen = []

    async def fake_batch(session, user, **kwargs):
        seen.append(user.id)
        return {"ran": True, "fetched": 0, "tried": 0}

    monkeypatch.setattr(unlock_backfill, "run_batch", fake_batch)

    result = await sync_tasks.run_unlock_backfill_tick(db)

    assert seen == [started.id]
    assert result == {"users": 1}


@pytest.mark.asyncio
async def test_one_users_failure_does_not_stop_the_tick(db, monkeypatch):
    first = make_user(db, steam_id="76561198000000001")
    second = make_user(db, steam_id="76561198000000002", name="Second")
    unlock_backfill.start(db, first)
    unlock_backfill.start(db, second)
    seen = []

    async def flaky(session, user, **kwargs):
        seen.append(user.id)
        if user.id == first.id:
            raise RuntimeError("boom")
        return {"ran": True}

    monkeypatch.setattr(unlock_backfill, "run_batch", flaky)

    await sync_tasks.run_unlock_backfill_tick(db)

    assert seen == [first.id, second.id]
