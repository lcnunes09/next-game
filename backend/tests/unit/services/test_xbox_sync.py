"""
Importing an Xbox library into the schema.

The interesting cases are the ones where Xbox and Steam disagree about what
they can tell us: a title with no playtime, a title with no achievements, and
the same game owned on both.
"""
from datetime import datetime, timezone

import platforms
from models import Game, GamePlatformRef, User, UserGame, UserGameSource
from services import library_rollup, xbox_sync
from services.xbox import XboxTitle
from tests.conftest import make_user


def _title(**kwargs) -> XboxTitle:
    base = dict(title_id="1884582337", name="Beast of Reincarnation", devices=["PC", "XboxSeries"])
    base.update(kwargs)
    return XboxTitle(**base)


def test_imports_a_title_as_a_library_entry(db):
    user = make_user(db)
    played = datetime(2026, 8, 20, tzinfo=timezone.utc)

    xbox_sync.upsert_title(db, user, _title(
        playtime_minutes=5424, last_played=played,
        achievements_unlocked=46, achievements_total=46,
        gamerscore=1000, gamerscore_total=1000,
    ))
    db.commit()

    ug = db.query(UserGame).one()
    source = db.query(UserGameSource).one()
    assert ug.game.name == "Beast of Reincarnation"
    assert source.platform == platforms.XBOX
    assert source.playtime_minutes == 5424
    assert source.points_earned == 1000


def test_a_fully_completed_game_is_played_not_playing(db):
    """
    The concrete check from the plan.

    Beast of Reincarnation is 46/46 with 90 hours. If this reads "playing", the
    completion signal is not reaching compute_auto_status.
    """
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        playtime_minutes=5424,
        last_played=datetime(2026, 8, 20, tzinfo=timezone.utc),
        achievements_unlocked=46, achievements_total=46,
    ))
    db.commit()

    assert db.query(UserGame).one().status == "played"


def test_a_launched_but_unplayed_game_is_backlog(db):
    """
    A last-played date alone does not mean the game was played.

    Xbox stamps one the moment a title is launched, and on a real account it was
    present on all 24 titles — so it cannot distinguish anything. Ryse has that
    stamp, no playtime, and 0 of 76 achievements: the owner confirmed they never
    played it. Backlog is the honest answer.
    """
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        title_id="209870", name="Ryse: Son of Rome",
        playtime_minutes=None,
        last_played=datetime(2025, 2, 23, tzinfo=timezone.utc),
        achievements_unlocked=0, achievements_total=76,
    ))
    db.commit()

    ug = db.query(UserGame).one()
    assert ug.status == "backlog"
    assert db.query(UserGameSource).one().playtime_minutes is None


def test_an_unlocked_achievement_alone_proves_it_was_played(db):
    """No playtime reported, but you cannot unlock an achievement without playing."""
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        title_id="4242", name="Achievement Only",
        playtime_minutes=None,
        last_played=datetime(2026, 1, 1, tzinfo=timezone.utc),
        achievements_unlocked=3, achievements_total=40,
    ))
    db.commit()

    assert db.query(UserGame).one().status == "playing"


def test_partial_completion_stays_playing(db):
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        title_id="1", name="Clair Obscur",
        playtime_minutes=1888,
        last_played=datetime(2026, 8, 23, tzinfo=timezone.utc),
        achievements_unlocked=14, achievements_total=55,
    ))
    db.commit()

    assert db.query(UserGame).one().status == "playing"


def test_syncing_twice_updates_rather_than_duplicates(db):
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(playtime_minutes=100))
    db.commit()
    xbox_sync.upsert_title(db, user, _title(playtime_minutes=5424))
    db.commit()

    assert db.query(UserGame).count() == 1
    assert db.query(UserGameSource).count() == 1
    assert db.query(UserGameSource).one().playtime_minutes == 5424


def test_mythic_unlocked_persists_and_stays_permanent_after_dlc(db):
    user = make_user(db)
    unlocked_at = datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9001",
        achievements_unlocked=2,
        achievements_total=2,
        achievement_entries=[
            {"external_key": "1", "unlocked": True, "unlocked_at": unlocked_at, "is_base_game": True},
            {"external_key": "2", "unlocked": True, "unlocked_at": unlocked_at, "is_base_game": True},
        ],
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.platform_extra["mythic_unlocked"] is True
    assert source.platform_extra["mythic_unlocked_at"] == unlocked_at.isoformat()

    # Later DLC drops overall completion below 100%, but Mythic stays unlocked.
    xbox_sync.upsert_title(db, user, _title(
        title_id="9001",
        achievements_unlocked=2,
        achievements_total=3,
        achievement_entries=[
            {"external_key": "1", "unlocked": True, "unlocked_at": unlocked_at, "is_base_game": True},
            {"external_key": "2", "unlocked": True, "unlocked_at": unlocked_at, "is_base_game": True},
            {"external_key": "3", "unlocked": False, "unlocked_at": None, "is_base_game": False},
        ],
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.platform_extra["mythic_unlocked"] is True
    assert source.platform_extra["mythic_unlocked_at"] == unlocked_at.isoformat()


def test_mythic_100_percent_1000g_is_unlocked(db):
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9010",
        achievements_unlocked=40,
        achievements_total=40,
        gamerscore=1000,
        gamerscore_total=1000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.platform_extra["mythic_unlocked"] is True


def test_mythic_heuristic_unlocks_at_1000g_when_dlc_raises_total(db):
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9011",
        achievements_unlocked=71,
        achievements_total=74,
        gamerscore=1650,
        gamerscore_total=2000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.platform_extra["mythic_unlocked"] is True


def test_mythic_below_1000g_without_full_completion_is_not_unlocked(db):
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9012",
        achievements_unlocked=40,
        achievements_total=44,
        gamerscore=800,
        gamerscore_total=1000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert not (source.platform_extra or {}).get("mythic_unlocked")


def test_mythic_manual_false_overrides_heuristic_and_100_pct_across_resync(db):
    user = make_user(db)
    unlocked_at = datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9013",
        achievements_unlocked=71,
        achievements_total=74,
        gamerscore=1650,
        gamerscore_total=2000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    source.platform_extra = {
        "mythic_manual": False,
        "mythic_unlocked": False,
        "mythic_unlocked_at": unlocked_at.isoformat(),
    }
    db.commit()

    # Re-sync with 1650/2000G (heuristic would unlock)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9013",
        achievements_unlocked=71,
        achievements_total=74,
        gamerscore=1650,
        gamerscore_total=2000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.platform_extra["mythic_manual"] is False
    assert source.platform_extra["mythic_unlocked"] is False
    assert source.platform_extra["mythic_unlocked_at"] == unlocked_at.isoformat()

    # Re-sync with 100% completion (auto rule would unlock)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9013",
        achievements_unlocked=40,
        achievements_total=40,
        gamerscore=1000,
        gamerscore_total=1000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.platform_extra["mythic_manual"] is False
    assert source.platform_extra["mythic_unlocked"] is False
    assert source.platform_extra["mythic_unlocked_at"] == unlocked_at.isoformat()


def test_mythic_manual_true_forces_mythic_below_1000g_across_resync(db):
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        title_id="9014",
        achievements_unlocked=40,
        achievements_total=44,
        gamerscore=800,
        gamerscore_total=1000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    source.platform_extra = {"mythic_manual": True, "mythic_unlocked": True}
    db.commit()

    xbox_sync.upsert_title(db, user, _title(
        title_id="9014",
        achievements_unlocked=40,
        achievements_total=44,
        gamerscore=800,
        gamerscore_total=1000,
    ))
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.platform_extra["mythic_manual"] is True
    assert source.platform_extra["mythic_unlocked"] is True


def test_a_confirmed_igdb_match_keeps_its_name_on_resync(db):
    """Once IGDB has matched an edition-specific catalog entry, Xbox's own
    catalog name must not silently override it on every sync (see
    psn_sync.py's upsert_game for the confirmed real-account case)."""
    from tests.conftest import make_game

    user = make_user(db)
    existing = make_game(db, name="Beast of Reincarnation: Special Edition", igdb_id=99999)
    db.add(GamePlatformRef(game_id=existing.id, platform=platforms.XBOX, platform_game_id="1884582337"))
    db.commit()

    xbox_sync.upsert_title(db, user, _title(playtime_minutes=100))
    db.commit()

    assert db.query(Game).one().name == "Beast of Reincarnation: Special Edition"


def test_a_game_owned_on_both_platforms_keeps_one_entry(db):
    """Evidence multiplies; library cards do not."""
    user = make_user(db)
    game = Game(name="Hades", steam_appid=1145360)
    db.add(game)
    db.flush()
    ug = UserGame(user_id=user.id, game_id=game.id)
    db.add(ug)
    db.flush()
    library_rollup.upsert_source(db, ug, platforms.STEAM, playtime_minutes=1200)
    db.add(GamePlatformRef(game_id=game.id, platform=platforms.XBOX, platform_game_id="777"))
    db.commit()

    xbox_sync.upsert_title(db, user, _title(title_id="777", name="Hades", playtime_minutes=300))
    db.commit()

    assert db.query(UserGame).count() == 1
    assert db.query(UserGameSource).count() == 2
    # playtime from both platforms counts toward the same game
    assert db.query(UserGame).one().playtime_minutes == 1500


def test_xbox_genres_are_kept_so_cleanup_cannot_delete_the_game(db):
    """
    A game with no genres is what the catalog cleanup deletes.

    Xbox's own genres are coarse but real, and they keep an imported title out
    of that sweep before IGDB matching has run.
    """
    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(genres=["Action & adventure"], release_year=2026))
    db.commit()

    game = db.query(Game).one()
    assert game.genres == ["Action & adventure"]
    assert game.release_year == 2026


def test_one_bad_title_does_not_abandon_the_rest(db):
    user = make_user(db)
    good = _title(title_id="1", name="Good Game", playtime_minutes=60)
    broken = _title(title_id="2", name=None)  # name is NOT NULL on games

    result = xbox_sync.import_library(db, user, [good, broken])

    assert result["imported"] == 1
    assert result["failed"] == 1
    assert db.query(UserGame).count() == 1


def test_achievement_entries_are_persisted_as_per_achievement_rows(db):
    """Unlike Steam/PSN, Xbox's own achievements call already returns full
    per-achievement detail for free — persisted here, during the normal
    sync, not fetched separately on demand."""
    from models import UserGameAchievement

    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title(
        achievements_unlocked=1, achievements_total=2,
        achievement_entries=[
            {"external_key": "1", "name": "First Steps", "description": "Take your first step.",
             "unlocked": True, "unlocked_at": datetime(2026, 1, 1, tzinfo=timezone.utc)},
            {"external_key": "2", "name": "Finish The Story", "description": "Complete the campaign.",
             "unlocked": False, "unlocked_at": None},
        ],
    ))
    db.commit()

    rows = db.query(UserGameAchievement).all()
    assert len(rows) == 2
    unlocked = next(r for r in rows if r.external_key == "1")
    assert unlocked.name == "First Steps"
    assert unlocked.unlocked is True
    locked = next(r for r in rows if r.external_key == "2")
    assert locked.unlocked is False


def test_no_achievement_entries_persists_nothing(db):
    from models import UserGameAchievement

    user = make_user(db)
    xbox_sync.upsert_title(db, user, _title())
    db.commit()

    assert db.query(UserGameAchievement).count() == 0
