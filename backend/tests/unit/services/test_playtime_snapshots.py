"""
Weekly playtime snapshots (specs/playtime-snapshots.md, Phase 1): one row per
user, game, platform and week, written repeatably and never invented.
"""
import itertools
from datetime import date, datetime, timezone

import platforms
from models import PlaytimeSnapshot, UserGameSource
from services import playtime_snapshots as snaps
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

# 2026-03-04 is a Wednesday; its week starts Monday 2026-03-02.
WED = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
NEXT_WED = datetime(2026, 3, 11, 12, 0, tzinfo=timezone.utc)


_appids = itertools.count(1000)


def _owned(db, user, name, platform=platforms.STEAM, minutes=600, **extra):
    game = make_game(db, steam_appid=next(_appids), name=name)
    entry = make_user_game(db, user, game, playtime_minutes=minutes or 0)
    source = make_user_game_source(db, entry, platform, playtime_minutes=minutes,
                                   platform_extra=extra.pop("platform_extra", None))
    for key, value in extra.items():
        setattr(source, key, value)
    db.commit()
    return game, entry, source


class TestWeekStart:
    def test_midweek_day_maps_to_its_monday(self):
        assert snaps.week_start_for(WED) == date(2026, 3, 2)

    def test_monday_and_sunday_belong_to_the_same_week(self):
        assert snaps.week_start_for(datetime(2026, 3, 2, 0, 0, tzinfo=timezone.utc)) == date(2026, 3, 2)
        assert snaps.week_start_for(datetime(2026, 3, 8, 23, 59, tzinfo=timezone.utc)) == date(2026, 3, 2)

    def test_week_can_start_in_the_previous_year(self):
        assert snaps.week_start_for(datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc)) == date(2026, 12, 28)

    def test_a_non_utc_time_is_read_in_utc(self):
        from datetime import timedelta
        late_sunday_west = datetime(2026, 3, 8, 22, 0, tzinfo=timezone(timedelta(hours=-5)))  # Monday 03:00 UTC
        assert snaps.week_start_for(late_sunday_west) == date(2026, 3, 9)

    def test_a_naive_time_is_taken_as_utc(self):
        assert snaps.week_start_for(datetime(2026, 3, 4, 12, 0)) == date(2026, 3, 2)


class TestRecordWeek:
    def test_first_run_writes_one_row_per_played_source(self, db):
        user = make_user(db)
        _owned(db, user, "A", minutes=600)
        _owned(db, user, "B", platform=platforms.XBOX, minutes=90)
        db.commit()

        written = snaps.record_week(db, user, now=WED)
        db.commit()

        assert written == 2
        rows = db.query(PlaytimeSnapshot).all()
        assert {(r.platform, r.playtime_minutes) for r in rows} == {("steam", 600), ("xbox", 90)}
        assert {r.week_start for r in rows} == {date(2026, 3, 2)}
        assert all(r.user_id == user.id for r in rows)

    def test_running_again_in_the_same_week_adds_nothing_and_changes_nothing(self, db):
        user = make_user(db)
        _owned(db, user, "A", minutes=600)
        snaps.record_week(db, user, now=WED)
        db.commit()
        first = db.query(PlaytimeSnapshot).one()
        stamp = first.recorded_at

        again = snaps.record_week(db, user, now=datetime(2026, 3, 6, 9, 0, tzinfo=timezone.utc))
        db.commit()

        assert again == 0
        assert db.query(PlaytimeSnapshot).count() == 1
        assert db.query(PlaytimeSnapshot).one().recorded_at == stamp

    def test_new_minutes_in_the_same_week_update_that_weeks_row(self, db):
        user = make_user(db)
        _, _, source = _owned(db, user, "A", minutes=600)
        snaps.record_week(db, user, now=WED)
        db.commit()
        source.playtime_minutes = 720
        db.commit()

        assert snaps.record_week(db, user, now=WED) == 1
        db.commit()

        assert db.query(PlaytimeSnapshot).one().playtime_minutes == 720

    def test_a_later_week_adds_a_row_and_leaves_the_earlier_one_alone(self, db):
        user = make_user(db)
        _, _, source = _owned(db, user, "A", minutes=600)
        snaps.record_week(db, user, now=WED)
        db.commit()
        source.playtime_minutes = 900
        db.commit()

        snaps.record_week(db, user, now=NEXT_WED)
        db.commit()

        rows = {r.week_start: r.playtime_minutes for r in db.query(PlaytimeSnapshot).all()}
        assert rows == {date(2026, 3, 2): 600, date(2026, 3, 9): 900}

    def test_unknown_minutes_stay_null_not_zero(self, db):
        user = make_user(db)
        _owned(db, user, "A", platform=platforms.XBOX, minutes=None,
               last_played=datetime(2026, 3, 1, tzinfo=timezone.utc))

        snaps.record_week(db, user, now=WED)
        db.commit()

        row = db.query(PlaytimeSnapshot).one()
        assert row.playtime_minutes is None
        assert row.last_played is not None

    def test_timezone_aware_times_do_not_make_a_repeat_run_look_like_a_change(self, db):
        user = make_user(db)
        _owned(db, user, "A", minutes=600, last_played=datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc),
               synced_at=datetime(2026, 3, 3, 6, 0, tzinfo=timezone.utc))
        snaps.record_week(db, user, now=WED)
        db.commit()

        assert snaps.record_week(db, user, now=WED) == 0

    def test_a_game_never_played_is_skipped(self, db):
        user = make_user(db)
        _owned(db, user, "Owned only", minutes=0)
        _owned(db, user, "Unknown, no date", platform=platforms.XBOX, minutes=None)

        assert snaps.record_week(db, user, now=WED) == 0
        assert db.query(PlaytimeSnapshot).count() == 0

    def test_switch_records_the_game_but_never_minutes(self, db):
        user = make_user(db)
        _owned(db, user, "Switch game", platform=platforms.SWITCH, minutes=480,
               last_played=datetime(2026, 3, 2, tzinfo=timezone.utc))

        snaps.record_week(db, user, now=WED)
        db.commit()

        row = db.query(PlaytimeSnapshot).one()
        assert row.platform == "switch"
        assert row.playtime_minutes is None
        assert row.last_played is not None

    def test_two_copies_on_one_platform_sum_known_minutes(self, db):
        user = make_user(db)
        _, entry, _ = _owned(db, user, "A", platform=platforms.PLAYSTATION, minutes=100)
        make_user_game_source(db, entry, platforms.PLAYSTATION, format="physical", playtime_minutes=50)

        snaps.record_week(db, user, now=WED)
        db.commit()

        assert db.query(PlaytimeSnapshot).one().playtime_minutes == 150

    def test_steam_two_week_minutes_are_kept(self, db):
        user = make_user(db)
        _owned(db, user, "A", minutes=600, platform_extra={"playtime_2weeks": 45})

        snaps.record_week(db, user, now=WED)
        db.commit()

        assert db.query(PlaytimeSnapshot).one().playtime_2weeks == 45

    def test_the_sync_time_of_the_source_is_kept_for_freshness(self, db):
        user = make_user(db)
        synced = datetime(2026, 3, 3, 6, 0, tzinfo=timezone.utc)
        _owned(db, user, "A", minutes=600, synced_at=synced)

        snaps.record_week(db, user, now=WED)
        db.commit()

        stored = db.query(PlaytimeSnapshot).one().synced_at
        assert stored.replace(tzinfo=None) == synced.replace(tzinfo=None)

    def test_one_platform_run_leaves_other_platforms_rows_alone(self, db):
        user = make_user(db)
        _, _, steam = _owned(db, user, "A", minutes=600)
        _, _, xbox = _owned(db, user, "B", platform=platforms.XBOX, minutes=90)
        snaps.record_week(db, user, now=WED)
        db.commit()
        steam.playtime_minutes = 700
        xbox.playtime_minutes = 190
        db.commit()

        snaps.record_week(db, user, platform=platforms.XBOX, now=WED)
        db.commit()

        by_platform = {r.platform: r.playtime_minutes for r in db.query(PlaytimeSnapshot).all()}
        assert by_platform == {"steam": 600, "xbox": 190}

    def test_other_users_games_are_not_recorded(self, db):
        mine = make_user(db, steam_id="76561198000000001")
        other = make_user(db, steam_id="76561198000000002", name="Other")
        _owned(db, other, "Theirs", minutes=300)

        assert snaps.record_week(db, mine, now=WED) == 0

    def test_existing_library_rows_are_not_modified(self, db):
        user = make_user(db)
        _, entry, source = _owned(db, user, "A", minutes=600)

        snaps.record_week(db, user, now=WED)
        db.commit()
        db.refresh(entry)
        db.refresh(source)

        assert entry.playtime_minutes == 600
        assert db.query(UserGameSource).one().playtime_minutes == 600


class TestCountsAndDelete:
    def test_counts_describe_the_history_without_exposing_games(self, db):
        user = make_user(db)
        _, _, source = _owned(db, user, "A", minutes=600)
        snaps.record_week(db, user, now=WED)
        db.commit()
        source.playtime_minutes = 700
        db.commit()
        snaps.record_week(db, user, now=NEXT_WED)
        db.commit()

        counts = snaps.snapshot_counts(db, user)

        assert counts == {"rows": 2, "weeks": 2, "first_week": date(2026, 3, 2), "last_week": date(2026, 3, 9)}

    def test_counts_for_an_empty_history(self, db):
        user = make_user(db)
        assert snaps.snapshot_counts(db, user) == {"rows": 0, "weeks": 0, "first_week": None, "last_week": None}

    def test_delete_removes_only_this_users_snapshots(self, db):
        mine = make_user(db, steam_id="76561198000000001")
        other = make_user(db, steam_id="76561198000000002", name="Other")
        _, _, _ = _owned(db, mine, "A", minutes=600)
        _owned(db, other, "B", minutes=300)
        snaps.record_week(db, mine, now=WED)
        snaps.record_week(db, other, now=WED)
        db.commit()

        removed = snaps.delete_all(db, mine)
        db.commit()

        assert removed == 1
        assert [r.user_id for r in db.query(PlaytimeSnapshot).all()] == [other.id]
        assert db.query(UserGameSource).count() == 2


class TestTimeComparison:
    def test_aware_and_naive_times_for_the_same_moment_compare_equal(self):
        aware = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)
        assert snaps._norm(aware) == snaps._norm(aware.replace(tzinfo=None))

    def test_a_different_moment_compares_unequal(self):
        aware = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)
        assert snaps._norm(aware) != snaps._norm(datetime(2026, 3, 1, 10, 0))

    def test_none_stays_none(self):
        assert snaps._norm(None) is None
