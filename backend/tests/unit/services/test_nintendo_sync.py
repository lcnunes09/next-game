"""
Importing a Nintendo Switch library into the schema.

The interesting case here is the platform has no achievement/trophy system at
all — every field that exists to carry achievement evidence on every other
platform's title dataclass simply doesn't exist on NintendoTitle. The load-
bearing check is that compute_auto_status() never promotes a Switch game to
"played" via achievement logic (it structurally cannot, since ach_total is
always 0), the exact same shape an achievement-less Steam title already has.
"""
from datetime import datetime, timezone

import platforms
from models import Game, GamePlatformRef, User, UserGame, UserGameSource
from services import library_rollup, nintendo_sync
from services.nintendo import NintendoTitle
from tests.conftest import make_user


def _title(**kwargs) -> NintendoTitle:
    base = dict(application_id="0100abc0012345", name="A Quiet Orchard")
    base.update(kwargs)
    return NintendoTitle(**base)


def test_imports_a_title_as_a_library_entry(db):
    user = make_user(db)
    played = datetime(2026, 8, 20, tzinfo=timezone.utc)

    nintendo_sync.upsert_title(db, user, _title(playtime_minutes=340, last_played=played))
    db.commit()

    ug = db.query(UserGame).one()
    source = db.query(UserGameSource).one()
    assert ug.game.name == "A Quiet Orchard"
    assert source.platform == platforms.SWITCH
    assert source.playtime_minutes == 340
    assert source.last_played is not None


def test_no_achievement_or_points_fields_are_ever_recorded(db):
    user = make_user(db)
    nintendo_sync.upsert_title(db, user, _title(playtime_minutes=6000))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.achievements_unlocked is None
    assert source.achievements_total is None
    assert source.completion_pct is None
    assert source.points_earned is None
    assert source.points_total is None


def test_a_heavily_played_game_never_reaches_played_via_achievement_logic(db):
    """
    The concrete check from the spec: 100 hours in a game with no
    achievement system must never read "played" through
    compute_auto_status()'s achievement branch — it can only ever settle
    at "playing", the same shape an achievement-less Steam title already
    has, since ach_total is structurally always 0 for a Switch title.
    """
    user = make_user(db)
    nintendo_sync.upsert_title(db, user, _title(playtime_minutes=6000))
    db.commit()

    ug = db.query(UserGame).one()
    assert ug.status == "playing"
    assert ug.achievement_count == 0
    assert ug.achievement_unlocked == 0


def test_resyncing_the_same_title_updates_rather_than_duplicates(db):
    user = make_user(db)
    nintendo_sync.upsert_title(db, user, _title(playtime_minutes=100))
    nintendo_sync.upsert_title(db, user, _title(playtime_minutes=250))
    db.commit()

    assert db.query(Game).count() == 1
    assert db.query(UserGame).count() == 1
    assert db.query(UserGameSource).count() == 1
    assert db.query(UserGameSource).one().playtime_minutes == 250


def test_a_confirmed_igdb_match_keeps_its_name_on_resync(db):
    user = make_user(db)
    nintendo_sync.upsert_title(db, user, _title(name="A Quiet Orchard"))
    game = db.query(Game).one()
    game.igdb_id = 999
    game.name = "A Quiet Orchard: Remastered"
    db.commit()

    nintendo_sync.upsert_title(db, user, _title(name="A Quiet Orchard"))
    db.commit()

    assert db.query(Game).one().name == "A Quiet Orchard: Remastered"


def test_a_second_sync_finds_the_same_game_by_application_id(db):
    user = make_user(db)
    nintendo_sync.upsert_title(db, user, _title())
    nintendo_sync.upsert_title(db, user, _title())
    db.commit()

    assert db.query(Game).count() == 1
    assert db.query(GamePlatformRef).count() == 1


def test_header_image_is_filled_only_when_missing(db):
    user = make_user(db)
    nintendo_sync.upsert_title(db, user, _title(image_url="https://img/a.png"))
    game = db.query(Game).one()
    assert game.header_image == "https://img/a.png"

    nintendo_sync.upsert_title(db, user, _title(image_url="https://img/b.png"))
    assert db.query(Game).one().header_image == "https://img/a.png"


class TestImportLibrary:
    def test_imports_every_title(self, db):
        user = make_user(db)
        titles = [
            _title(application_id="app-1", name="A Quiet Orchard", playtime_minutes=100),
            _title(application_id="app-2", name="Second Wind", playtime_minutes=200),
        ]
        result = nintendo_sync.import_library(db, user, titles)

        assert result["imported"] == 2
        assert result["with_playtime"] == 2
        assert result["failed"] == 0
        assert db.query(UserGame).count() == 2

    def test_one_bad_title_does_not_abandon_the_rest(self, db):
        user = make_user(db)
        titles = [
            _title(application_id="app-1", name="A Quiet Orchard", playtime_minutes=100),
            _title(application_id=None, name=None),  # missing the id the game/ref lookup needs
            _title(application_id="app-3", name="Second Wind", playtime_minutes=50),
        ]
        result = nintendo_sync.import_library(db, user, titles)

        assert result["imported"] == 2
        assert result["failed"] == 1
        assert db.query(UserGame).count() == 2

    def test_zero_titles_is_a_clean_no_op(self, db):
        user = make_user(db)
        result = nintendo_sync.import_library(db, user, [])
        assert result == {
            "imported": 0, "with_playtime": 0, "failed": 0,
            "synced_at": result["synced_at"],
        }
