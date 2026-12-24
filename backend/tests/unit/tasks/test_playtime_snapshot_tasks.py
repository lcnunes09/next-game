"""
When playtime snapshots are recorded (specs/playtime-snapshots.md, Phase 1):
every week on the scheduler, and right after a platform sync finishes. A
snapshot problem must never turn a finished sync into a failed one.
"""
from datetime import date

import platforms
from models import PlatformAccount, PlaytimeSnapshot
from tasks import sync_tasks
from tasks.celery_app import celery_app
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source


def _library(db, user, platform):
    game = make_game(db, steam_appid=4242, name="Played game")
    entry = make_user_game(db, user, game, playtime_minutes=300)
    make_user_game_source(db, entry, platform, playtime_minutes=300)
    db.commit()


def _account(db, user, platform):
    account = PlatformAccount(user_id=user.id, platform=platform, platform_user_id="p-id", oauth_token="fake-token")
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def test_every_user_is_recorded_by_the_weekly_job(db):
    first = make_user(db, steam_id="76561198000000001")
    second = make_user(db, steam_id="76561198000000002", name="Second")
    _library(db, first, platforms.STEAM)
    game = make_game(db, steam_appid=4343, name="Other game")
    make_user_game_source(db, make_user_game(db, second, game, playtime_minutes=60), platforms.XBOX, playtime_minutes=60)
    db.commit()

    result = sync_tasks.record_all_playtime_snapshots(db)

    assert result == {"users": 2, "rows": 2}
    assert {r.user_id for r in db.query(PlaytimeSnapshot).all()} == {first.id, second.id}


def test_one_users_failure_does_not_stop_the_others(db, monkeypatch):
    first = make_user(db, steam_id="76561198000000001")
    second = make_user(db, steam_id="76561198000000002", name="Second")
    _library(db, second, platforms.STEAM)
    real = sync_tasks.playtime_snapshots.record_week

    def flaky(session, user, **kwargs):
        if user.id == first.id:
            raise RuntimeError("boom")
        return real(session, user, **kwargs)

    monkeypatch.setattr(sync_tasks.playtime_snapshots, "record_week", flaky)

    result = sync_tasks.record_all_playtime_snapshots(db)

    assert result == {"users": 2, "rows": 1, "failed": 1}
    assert [r.user_id for r in db.query(PlaytimeSnapshot).all()] == [second.id]


def test_the_weekly_job_is_scheduled_after_the_daily_steam_sync():
    schedule = celery_app.conf.beat_schedule
    entry = schedule["record-playtime-snapshots-weekly"]
    assert entry["task"] == "tasks.sync_tasks.record_playtime_snapshots_task"


def test_a_playstation_sync_records_this_weeks_snapshot(db, monkeypatch):
    user = make_user(db)
    account = _account(db, user, platforms.PLAYSTATION)
    _library(db, user, platforms.PLAYSTATION)
    monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
    monkeypatch.setattr("services.psn_sync.import_library", lambda d, u, t: {"imported": 0})

    result = sync_tasks.run_psn_sync(db, account)

    assert "error" not in result
    row = db.query(PlaytimeSnapshot).one()
    assert (row.platform, row.playtime_minutes) == ("playstation", 300)
    assert row.week_start.weekday() == 0 and isinstance(row.week_start, date)


def test_a_switch_sync_records_the_game_without_minutes(db, monkeypatch):
    from datetime import datetime, timezone

    user = make_user(db)
    account = _account(db, user, platforms.SWITCH)
    game = make_game(db, steam_appid=5151, name="Switch game")
    entry = make_user_game(db, user, game, playtime_minutes=120)
    source = make_user_game_source(db, entry, platforms.SWITCH, playtime_minutes=120)
    source.last_played = datetime(2026, 3, 1, tzinfo=timezone.utc)
    db.commit()
    monkeypatch.setattr("services.nintendo.fetch_library", lambda t, n: {"titles": [], "device_count": 1})
    monkeypatch.setattr("services.nintendo_sync.import_library", lambda d, u, t: {"imported": 0})

    sync_tasks.run_switch_sync(db, account)

    row = db.query(PlaytimeSnapshot).one()
    assert (row.platform, row.playtime_minutes) == ("switch", None)


def test_a_failed_sync_records_nothing(db, monkeypatch):
    user = make_user(db)
    account = _account(db, user, platforms.PLAYSTATION)
    _library(db, user, platforms.PLAYSTATION)
    monkeypatch.setattr("services.psn.fetch_library", lambda token: (_ for _ in ()).throw(RuntimeError("down")))

    result = sync_tasks.run_psn_sync(db, account)

    assert result == {"error": "sync_failed"}
    assert db.query(PlaytimeSnapshot).count() == 0


def test_a_snapshot_error_does_not_fail_the_sync(db, monkeypatch):
    user = make_user(db)
    account = _account(db, user, platforms.PLAYSTATION)
    monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
    monkeypatch.setattr("services.psn_sync.import_library", lambda d, u, t: {"imported": 3})
    monkeypatch.setattr(sync_tasks.playtime_snapshots, "record_week",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))

    result = sync_tasks.run_psn_sync(db, account)

    assert result == {"imported": 3}
    assert account.sync_last_error is None
    assert account.sync_started_at is None


def test_a_snapshot_error_keeps_the_syncs_finish_time(db, monkeypatch):
    user = make_user(db)
    account = _account(db, user, platforms.PLAYSTATION)
    monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
    monkeypatch.setattr("services.psn_sync.import_library", lambda d, u, t: {"imported": 3})
    monkeypatch.setattr(sync_tasks.playtime_snapshots, "record_week",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))
    account.sync_last_error = "old problem"
    db.commit()

    sync_tasks.run_psn_sync(db, account)
    db.expire_all()

    saved = db.get(PlatformAccount, account.id)
    assert saved.last_sync_at is not None
    assert saved.sync_last_error is None


def test_a_failing_rollback_still_does_not_raise(db, monkeypatch):
    user = make_user(db)
    monkeypatch.setattr(sync_tasks.playtime_snapshots, "record_week",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    with monkeypatch.context() as broken:
        broken.setattr(db, "rollback", lambda: (_ for _ in ()).throw(RuntimeError("connection lost")))
        sync_tasks.record_playtime_snapshot(db, user.id, platforms.STEAM)


def test_the_helper_records_for_the_steam_sync_path(db):
    user = make_user(db)
    _library(db, user, platforms.STEAM)

    sync_tasks.record_playtime_snapshot(db, user.id, platforms.STEAM)

    assert db.query(PlaytimeSnapshot).one().platform == "steam"
