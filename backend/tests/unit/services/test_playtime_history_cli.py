"""`next-game playtime-history` backend commands (specs/playtime-snapshots.md,
Phase 2): counts only, and a delete that needs an explicit --yes."""
from datetime import datetime, timezone

import platforms
from models import PlaytimeSnapshot, UserGameSource
from services import playtime_history_cli as cli
from services import playtime_snapshots as snaps
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

WED = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)


def _recorded(db, user, appid=1):
    game = make_game(db, steam_appid=appid, name=f"G{appid}")
    make_user_game_source(db, make_user_game(db, user, game, playtime_minutes=60), platforms.STEAM, playtime_minutes=60)
    snaps.record_week(db, user, now=WED)
    db.commit()


def test_status_prints_counts_and_never_a_game_name(db):
    user = make_user(db)
    _recorded(db, user)

    code, lines = cli.run(["status"], db)

    assert code == 0
    assert lines == ["rows: 1", "weeks recorded: 1", "first week: 2026-03-02", "latest week: 2026-03-02"]
    assert not any("G1" in line for line in lines)


def test_status_with_no_history_says_so(db):
    make_user(db)
    code, lines = cli.run(["status"], db)
    assert code == 0
    assert lines == ["rows: 0", "weeks recorded: 0"]


def test_status_adds_up_every_account(db):
    _recorded(db, make_user(db, steam_id="76561198000000001"), appid=1)
    _recorded(db, make_user(db, steam_id="76561198000000002", name="B"), appid=2)

    _, lines = cli.run(["status"], db)

    assert lines[0] == "rows: 2"


def test_delete_without_yes_removes_nothing(db):
    _recorded(db, make_user(db))

    code, lines = cli.run(["delete"], db)

    assert code == 2
    assert "--yes" in lines[0]
    assert db.query(PlaytimeSnapshot).count() == 1


def test_delete_with_yes_removes_only_the_history(db):
    _recorded(db, make_user(db))

    code, lines = cli.run(["delete", "--yes"], db)
    db.commit()

    assert code == 0 and lines == ["deleted rows: 1"]
    assert db.query(PlaytimeSnapshot).count() == 0
    assert db.query(UserGameSource).count() == 1


def test_an_unknown_command_prints_usage(db):
    code, lines = cli.run(["frobnicate"], db)
    assert code == 2 and lines[0].startswith("usage:")


def test_status_counts_play_changes_and_delete_removes_them(db):
    from models import PlayChange
    user = make_user(db)
    _recorded(db, user)
    game = db.query(PlaytimeSnapshot).first().game_id
    db.add(PlayChange(user_id=user.id, game_id=game, platform="steam", observed_on=WED.date(), minutes_gained=30,
                      window_start=WED.replace(tzinfo=None), days_since_check=1))
    db.commit()

    _, lines = cli.run(["status"], db)
    assert "play changes: 1" in lines

    code, out = cli.run(["delete", "--yes"], db)
    assert code == 0 and out == ["deleted rows: 2"]
    assert db.query(PlayChange).count() == 0
