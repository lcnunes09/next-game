"""`next-game data wrap-up-coverage` backend command (specs/year-wrap-up-truthful-data.md,
Phase 2): one line per card with counts only, read-only, never a game name."""
from datetime import date, datetime

from sqlalchemy import text

from services import wrap_up_coverage_cli as cli
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

YEAR = date.today().year


def _played(db, user, name, appid):
    game = make_game(db, steam_appid=appid, name=name, release_year=2001, genres=["Puzzle"])
    ug = make_user_game(db, user, game, playtime_minutes=60, status="playing")
    source = make_user_game_source(db, ug, "steam", playtime_minutes=60)
    source.last_played = datetime(YEAR, 1, 15)
    db.commit()


def test_prints_a_header_and_one_line_per_card(db):
    make_user(db)
    code, lines = cli.run([], db)
    assert code == 0
    assert lines[0] == f"Year wrap-up coverage for {YEAR} (counts only)"
    assert len(lines) == 1 + 12
    assert lines[1].startswith("total_hours: ")


def test_a_card_line_shows_basis_status_and_floor(db):
    user = make_user(db)
    _played(db, user, "Secret Game Name", 1)
    _, lines = cli.run([], db)
    taste = next(line for line in lines if line.startswith("taste: "))
    assert taste == "taste: none, no_data, floor 8 (have 1)"


def test_a_covered_card_shows_its_counts(db):
    user = make_user(db)
    for i in range(5):
        _played(db, user, f"G{i}", 10 + i)
    _, lines = cli.run([], db)
    line = next(line for line in lines if line.startswith("new_vs_classic: "))
    assert line == "new_vs_classic: measured, available, 5 of 5 games, floor 5 (have 5)"


def test_the_year_can_be_chosen(db):
    make_user(db)
    code, lines = cli.run([str(YEAR - 1)], db)
    assert code == 0
    assert lines[0] == f"Year wrap-up coverage for {YEAR - 1} (counts only)"


def test_a_bad_year_is_refused_with_usage(db):
    make_user(db)
    for bad in ("abc", "1999", str(YEAR + 1), "2025 2026"):
        code, lines = cli.run(bad.split(), db)
        assert code == 2
        assert lines == [cli.USAGE]


def test_never_prints_a_game_name(db):
    user = make_user(db)
    _played(db, user, "Secret Game Name", 1)
    _, lines = cli.run([], db)
    assert not any("Secret" in line for line in lines)


def test_reads_only(db):
    user = make_user(db)
    _played(db, user, "A", 1)
    db.commit()
    before = db.execute(text("select count(*) from user_games")).scalar()
    cli.run([], db)
    assert not db.dirty and not db.new
    assert db.execute(text("select count(*) from user_games")).scalar() == before


def test_says_so_when_there_is_no_account(db):
    code, lines = cli.run([], db)
    assert code == 0
    assert lines == ["No account yet."]
