"""
upsert_source's format-aware find-or-create behavior.

format is an independent axis from platform (see UserGameSource.format's
own docstring) — the same platform can hold a digital row and a physical
row side by side, and each must update in place on a repeat call rather
than creating duplicates or colliding with the other format.
"""
from models import UserGame, UserGameSource
from services import library_rollup
from tests.conftest import make_game, make_user, make_user_game


def _user_game(db):
    user = make_user(db)
    game = make_game(db)
    return make_user_game(db, user, game)


def test_defaults_to_digital_when_format_is_not_passed(db):
    user_game = _user_game(db)

    library_rollup.upsert_source(db, user_game, "ps5", playtime_minutes=10)

    source = db.query(UserGameSource).one()
    assert source.platform == "ps5"
    assert source.format == "digital"


def test_a_physical_and_digital_copy_on_the_same_platform_are_two_rows(db):
    user_game = _user_game(db)

    library_rollup.upsert_source(db, user_game, "ps4", format="digital", playtime_minutes=5)
    library_rollup.upsert_source(db, user_game, "ps4", format="physical", playtime_minutes=20)

    sources = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).all()
    assert len(sources) == 2
    by_format = {s.format: s.playtime_minutes for s in sources}
    assert by_format == {"digital": 5, "physical": 20}


def test_a_repeat_call_with_the_same_platform_and_format_updates_in_place(db):
    user_game = _user_game(db)

    library_rollup.upsert_source(db, user_game, "ps5", format="physical", playtime_minutes=5)
    library_rollup.upsert_source(db, user_game, "ps5", format="physical", playtime_minutes=15)

    source = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).one()
    assert source.playtime_minutes == 15
