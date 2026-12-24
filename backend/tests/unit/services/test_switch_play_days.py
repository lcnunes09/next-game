"""Switch play days (specs/playtime-snapshots.md, Phase 3): which days a Switch
game was played, with no minutes, so the wrap-up calendar and streaks can
include Switch while hours stay games-only."""
from datetime import date, datetime, timezone

from models import Game, SwitchPlayDay
from services import game_merge, nintendo_sync, playtime_snapshots, switch_play_days
from services.nintendo import NintendoTitle
from tests.conftest import make_game, make_user


def _title(dates, app_id="0100abc0012345", name="A Quiet Orchard"):
    return NintendoTitle(application_id=app_id, name=name, playtime_minutes=90,
                         last_played=datetime(2026, 8, 20, tzinfo=timezone.utc), play_dates=list(dates))


def _days(db):
    return sorted((d.game_id, d.play_date) for d in db.query(SwitchPlayDay).all())


def test_import_records_one_row_per_played_day(db):
    user = make_user(db)
    nintendo_sync.import_library(db, user, [_title([date(2026, 8, 1), date(2026, 8, 3)])])

    rows = db.query(SwitchPlayDay).all()
    assert sorted(r.play_date for r in rows) == [date(2026, 8, 1), date(2026, 8, 3)]
    assert all(r.user_id == user.id for r in rows)


def test_a_second_import_adds_nothing_twice_and_keeps_old_days(db):
    user = make_user(db)
    nintendo_sync.import_library(db, user, [_title([date(2026, 8, 1), date(2026, 8, 3)])])
    # The service forgets the oldest day: it must stay recorded.
    nintendo_sync.import_library(db, user, [_title([date(2026, 8, 3), date(2026, 8, 5)])])

    assert sorted(r.play_date for r in db.query(SwitchPlayDay).all()) == [
        date(2026, 8, 1), date(2026, 8, 3), date(2026, 8, 5)]


def test_no_minutes_are_stored_in_the_play_day_table():
    assert {c.name for c in SwitchPlayDay.__table__.columns} == {"id", "user_id", "game_id", "play_date", "recorded_at"}


def test_a_title_with_no_days_adds_no_rows(db):
    user = make_user(db)
    nintendo_sync.import_library(db, user, [_title([])])
    assert db.query(SwitchPlayDay).count() == 0


def test_days_are_kept_per_user(db):
    first = make_user(db)
    second = make_user(db, steam_id="76561198000000002", name="Second")
    nintendo_sync.import_library(db, first, [_title([date(2026, 8, 1)])])
    nintendo_sync.import_library(db, second, [_title([date(2026, 8, 1)])])
    assert db.query(SwitchPlayDay).count() == 2


def test_counts_and_delete_cover_play_days(db):
    user = make_user(db)
    other = make_user(db, steam_id="76561198000000002", name="Second")
    nintendo_sync.import_library(db, user, [_title([date(2026, 8, 1), date(2026, 8, 3)])])
    nintendo_sync.import_library(db, other, [_title([date(2026, 8, 1)])])

    assert switch_play_days.counts(db, user) == {"days": 2, "first_day": date(2026, 8, 1), "last_day": date(2026, 8, 3)}
    assert switch_play_days.delete_all(db, user) == 2
    assert db.query(SwitchPlayDay).count() == 1


def test_playtime_history_delete_removes_play_days_too(db):
    from services import playtime_history_cli as cli
    user = make_user(db)
    nintendo_sync.import_library(db, user, [_title([date(2026, 8, 1)])])
    db.commit()

    code, lines = cli.run(["delete", "--yes"], db)

    assert code == 0 and db.query(SwitchPlayDay).count() == 0
    assert lines == ["deleted rows: 1"]


def test_status_reports_play_days_without_game_names(db):
    from services import playtime_history_cli as cli
    user = make_user(db)
    nintendo_sync.import_library(db, user, [_title([date(2026, 8, 1), date(2026, 8, 3)])])
    db.commit()

    code, lines = cli.run(["status"], db)

    assert code == 0
    assert "switch play days: 2" in lines
    assert not any("Orchard" in line for line in lines)


def test_merge_moves_play_days_to_the_kept_game(db):
    user = make_user(db)
    nintendo_sync.import_library(db, user, [_title([date(2026, 8, 1), date(2026, 8, 3)])])
    loser = db.get(Game, db.query(SwitchPlayDay).first().game_id)
    winner = make_game(db, name="Kept", steam_appid=42)
    db.add(SwitchPlayDay(user_id=user.id, game_id=winner.id, play_date=date(2026, 8, 1),
                         recorded_at=datetime(2026, 8, 2)))
    db.commit()

    game_merge.merge(db, loser=loser, winner=winner)
    db.commit()

    assert _days(db) == [(winner.id, date(2026, 8, 1)), (winner.id, date(2026, 8, 3))]
