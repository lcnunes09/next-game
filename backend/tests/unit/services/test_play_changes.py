"""Play-change log (specs/year-wrap-up-truthful-data.md, play-change log): one row per
game and platform whose lifetime minutes grew since that game's previous check
after a sync. Nothing is back-filled and nothing is invented."""
import itertools
from datetime import date, datetime, timedelta, timezone

import platforms
from models import PlayBaseline, PlayChange
from services import play_changes
from services import playtime_snapshots as snaps
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

T1 = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
T2 = T1 + timedelta(days=1)
T6 = T1 + timedelta(days=6)

_appids = itertools.count(5000)


def _owned(db, user, platform=platforms.STEAM, minutes=600):
    game = make_game(db, steam_appid=next(_appids), name="Some game")
    entry = make_user_game(db, user, game, playtime_minutes=minutes or 0)
    source = make_user_game_source(db, entry, platform, playtime_minutes=minutes)
    db.commit()
    return game, source


def _sync(db, user, source, minutes, when, platform=platforms.STEAM):
    source.playtime_minutes = minutes
    db.commit()
    snaps.record_week(db, user, platform=platform, now=when)
    db.commit()


def _rows(db):
    return db.query(PlayChange).order_by(PlayChange.id).all()


def test_the_first_sync_only_sets_a_baseline_and_logs_nothing(db):
    user = make_user(db)
    _owned(db, user)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    db.commit()
    assert _rows(db) == []
    assert db.query(PlayBaseline).one().minutes == 600


def test_a_grown_total_is_logged_with_the_minutes_gained_and_the_window(db):
    user = make_user(db)
    game, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    db.commit()

    _sync(db, user, source, 660, T2)

    (row,) = _rows(db)
    assert (row.user_id, row.game_id, row.platform) == (user.id, game.id, "steam")
    assert row.observed_on == date(2026, 3, 5)
    assert row.minutes_gained == 60
    assert row.window_start == T1.replace(tzinfo=None)
    assert row.days_since_check == 1


def test_a_game_first_seen_after_the_baseline_logs_nothing_until_it_grows(db):
    user = make_user(db)
    _owned(db, user)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    _, newcomer = _owned(db, user, minutes=300)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T2)
    db.commit()
    assert _rows(db) == []
    _sync(db, user, newcomer, 330, T6)
    assert [(r.minutes_gained, r.days_since_check) for r in _rows(db)] == [(30, 5)]


def test_an_unchanged_total_logs_nothing(db):
    user = make_user(db)
    _, source = _owned(db, user)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    _sync(db, user, source, 600, T2)
    assert _rows(db) == []


def test_a_dip_then_recovery_logs_nothing(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=6000)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    _sync(db, user, source, 100, T1 + timedelta(hours=6))
    _sync(db, user, source, 6000, T2)
    assert _rows(db) == []
    _sync(db, user, source, 6030, T6)
    assert [r.minutes_gained for r in _rows(db)] == [30]


def test_an_unknown_total_logs_nothing_and_keeps_the_baseline(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    _sync(db, user, source, None, T2)
    assert _rows(db) == []
    assert db.query(PlayBaseline).one().minutes == 600


def test_the_window_runs_from_that_games_previous_check_even_when_nothing_changed(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    _sync(db, user, source, 600, T2)
    _sync(db, user, source, 720, T6)
    (row,) = _rows(db)
    assert row.minutes_gained == 120
    assert row.window_start == T2.replace(tzinfo=None)
    assert row.days_since_check == 5


def test_the_window_is_measured_in_time_and_rounded_up(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    late = datetime(2026, 3, 2, 23, 59, tzinfo=timezone.utc)
    snaps.record_week(db, user, platform=platforms.STEAM, now=late)
    _sync(db, user, source, 660, late + timedelta(minutes=2))        # two minutes, across midnight
    _sync(db, user, source, 720, late + timedelta(minutes=2, hours=47))
    _sync(db, user, source, 780, late + timedelta(minutes=2, hours=47 + 49))
    assert [r.days_since_check for r in _rows(db)] == [1, 2, 3]


def test_each_platform_keeps_its_own_baselines(db):
    user = make_user(db)
    _, steam = _owned(db, user, minutes=600)
    _, xbox = _owned(db, user, platform=platforms.XBOX, minutes=60)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    snaps.record_week(db, user, platform=platforms.XBOX, now=T1)
    _sync(db, user, steam, 660, T2)
    _sync(db, user, xbox, 120, T6, platform=platforms.XBOX)
    assert {r.platform: r.days_since_check for r in _rows(db)} == {"steam": 1, "xbox": 6}


def test_the_weekly_job_logs_nothing_and_sets_no_baseline(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, now=T1)
    source.playtime_minutes = 900
    db.commit()
    snaps.record_week(db, user, now=T2)
    db.commit()
    assert _rows(db) == []
    assert db.query(PlayBaseline).count() == 0


def test_switch_minutes_are_never_logged(db):
    user = make_user(db)
    _, source = _owned(db, user, platform=platforms.SWITCH, minutes=600)
    snaps.record_week(db, user, platform=platforms.SWITCH, now=T1)
    _sync(db, user, source, 900, T2, platform=platforms.SWITCH)
    assert _rows(db) == []
    assert db.query(PlayBaseline).count() == 0


def test_forgetting_a_platform_drops_its_baselines_so_a_new_account_starts_clean(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    play_changes.forget_platform(db, user, platforms.STEAM)
    db.commit()
    _sync(db, user, source, 9000, T2)  # a different account's higher total
    assert _rows(db) == []
    assert db.query(PlayBaseline).one().minutes == 9000


def test_a_merged_game_starts_from_a_fresh_baseline(db):
    user = make_user(db)
    game, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    play_changes.forget_game(db, game.id)
    db.commit()
    _sync(db, user, source, 1200, T2)  # the merged total
    assert _rows(db) == []


def test_a_day_counts_as_a_play_day_only_for_a_short_window():
    day = lambda gap: PlayChange(days_since_check=gap)  # noqa: E731
    assert play_changes.is_play_day(day(1)) and play_changes.is_play_day(day(2))
    assert not play_changes.is_play_day(day(3))


def test_counts_and_delete_cover_the_log_and_the_baselines(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=T1)
    _sync(db, user, source, 660, T2)
    assert play_changes.counts(db, user) == {"rows": 1}
    removed = play_changes.delete_all(db, user)
    db.commit()
    assert removed == 2 and _rows(db) == [] and db.query(PlayBaseline).count() == 0
