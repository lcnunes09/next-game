"""Play-change log (specs/year-wrap-up-truthful-data.md, play-change log): one row per
game and platform whose lifetime minutes grew between two checks after a sync."""
import itertools
from datetime import date, datetime, timezone

import platforms
from models import PlayChange, PlaytimeCheck
from services import play_changes
from services import playtime_snapshots as snaps
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

DAY1 = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
DAY2 = datetime(2026, 3, 5, 12, 0, tzinfo=timezone.utc)
DAY6 = datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)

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


def test_the_first_check_only_sets_a_baseline_and_logs_nothing(db):
    user = make_user(db)
    _owned(db, user)
    snaps.record_week(db, user, platform=platforms.STEAM, now=DAY1)
    db.commit()
    assert _rows(db) == []


def test_a_grown_total_is_logged_with_the_minutes_gained_and_the_days_since_the_last_check(db):
    user = make_user(db)
    game, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=DAY1)
    db.commit()

    _sync(db, user, source, 660, DAY2)

    (row,) = _rows(db)
    assert (row.user_id, row.game_id, row.platform) == (user.id, game.id, "steam")
    assert row.observed_on == date(2026, 3, 5)
    assert row.minutes_gained == 60
    assert row.days_since_check == 1


def test_an_unchanged_total_logs_nothing(db):
    user = make_user(db)
    _, source = _owned(db, user)
    snaps.record_week(db, user, platform=platforms.STEAM, now=DAY1)
    _sync(db, user, source, 600, DAY2)
    assert _rows(db) == []


def test_a_shrinking_or_unknown_total_logs_nothing(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=DAY1)
    _sync(db, user, source, 500, DAY2)
    _sync(db, user, source, None, DAY6)
    assert _rows(db) == []


def test_the_gap_counts_from_the_last_check_even_when_nothing_changed_in_between(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=DAY1)
    _sync(db, user, source, 600, DAY2)
    _sync(db, user, source, 720, DAY6)
    (row,) = _rows(db)
    assert row.minutes_gained == 120
    assert row.days_since_check == 5


def test_the_gap_is_unknown_when_the_platform_has_no_earlier_check(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, now=DAY1)  # the weekly job: records the baseline, marks no check
    db.commit()
    _sync(db, user, source, 660, DAY2)
    (row,) = _rows(db)
    assert row.minutes_gained == 60 and row.days_since_check is None


def test_the_weekly_job_logs_nothing_and_marks_no_check(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, now=DAY1)
    source.playtime_minutes = 900
    db.commit()
    snaps.record_week(db, user, now=DAY2)
    db.commit()
    assert _rows(db) == []
    assert db.query(PlaytimeCheck).count() == 0


def test_each_platform_keeps_its_own_check_time(db):
    user = make_user(db)
    _, steam = _owned(db, user, minutes=600)
    _, xbox = _owned(db, user, platform=platforms.XBOX, minutes=60)
    snaps.record_week(db, user, platform=platforms.STEAM, now=DAY1)
    snaps.record_week(db, user, platform=platforms.XBOX, now=DAY1)
    _sync(db, user, steam, 660, DAY2)
    _sync(db, user, xbox, 120, DAY6, platform=platforms.XBOX)
    by_platform = {r.platform: r.days_since_check for r in _rows(db)}
    assert by_platform == {"steam": 1, "xbox": 6}


def test_switch_minutes_are_never_logged(db):
    user = make_user(db)
    _, source = _owned(db, user, platform=platforms.SWITCH, minutes=600)
    snaps.record_week(db, user, platform=platforms.SWITCH, now=DAY1)
    _sync(db, user, source, 900, DAY2, platform=platforms.SWITCH)
    assert _rows(db) == []


def test_a_day_counts_as_a_play_day_only_for_a_short_gap():
    day = lambda gap: PlayChange(days_since_check=gap)  # noqa: E731
    assert play_changes.is_play_day(day(1)) and play_changes.is_play_day(day(2))
    assert not play_changes.is_play_day(day(3))
    assert not play_changes.is_play_day(day(None))


def test_counts_and_delete_cover_the_log_and_the_check_times(db):
    user = make_user(db)
    _, source = _owned(db, user, minutes=600)
    snaps.record_week(db, user, platform=platforms.STEAM, now=DAY1)
    _sync(db, user, source, 660, DAY2)
    assert play_changes.counts(db, user) == {"rows": 1}
    removed = play_changes.delete_all(db, user)
    db.commit()
    assert removed == 2 and _rows(db) == [] and db.query(PlaytimeCheck).count() == 0
