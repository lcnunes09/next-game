"""
The multi-platform tables (0027).

These exist so that adding PlayStation is a constant in platforms.py plus a
provider, not another migration. The tests below pin the properties that make
that true — if one fails, the schema has stopped being platform-neutral.
"""
import pytest
from sqlalchemy.exc import IntegrityError

import platforms
from models import Game, GamePlatformRef, PlatformAccount, User, UserGame, UserGameSource


def _user(db, steam_id="76561198010384944"):
    user = User(steam_id=steam_id)
    db.add(user)
    db.flush()
    return user


def _owned(db, user, name="Some Game", **kwargs):
    game = Game(name=name, **kwargs)
    db.add(game)
    db.flush()
    ug = UserGame(user_id=user.id, game_id=game.id)
    db.add(ug)
    db.flush()
    return game, ug


# ── platform neutrality ───────────────────────────────────────────────────────

def test_no_column_is_named_after_a_platform():
    """A platform-specific column is the thing this design exists to avoid."""
    for model in (PlatformAccount, GamePlatformRef, UserGameSource):
        for column in model.__table__.columns:
            for name in platforms.ALL:
                assert name not in column.name.lower(), (
                    f"{model.__tablename__}.{column.name} names a platform; "
                    "platform belongs in the `platform` value column"
                )


def test_a_third_platform_needs_no_schema_change(db):
    """PlayStation is the next one — it must already fit."""
    user = _user(db)
    _, ug = _owned(db, user, name="Bloodborne")

    db.add(PlatformAccount(
        user_id=user.id, platform=platforms.PLAYSTATION,
        platform_user_id="psn-account-id", display_name="Sonctka",
    ))
    db.add(UserGameSource(
        user_game_id=ug.id, platform=platforms.PLAYSTATION,
        platform_game_id="CUSA00900_00", playtime_minutes=2400,
        achievements_unlocked=31, achievements_total=40, completion_pct=77.5,
        points_earned=900, points_total=1230,
        platform_extra={"trophy_level": 12},
    ))
    db.commit()

    src = db.query(UserGameSource).filter_by(platform=platforms.PLAYSTATION).one()
    assert src.playtime_minutes == 2400
    assert src.platform_extra["trophy_level"] == 12


# ── the rules that protect the data ───────────────────────────────────────────

def test_playtime_distinguishes_unknown_from_zero(db):
    """
    Null means "played, duration unknown"; 0 means "never launched".

    Some Xbox titles report no playtime at all. Collapsing that to 0 would tell
    the recommender the user ignored a game they actually finished.
    """
    user = _user(db)
    _, ug1 = _owned(db, user, name="Ryse: Son of Rome")
    _, ug2 = _owned(db, user, name="Never Opened")

    db.add(UserGameSource(user_game_id=ug1.id, platform=platforms.XBOX, playtime_minutes=None))
    db.add(UserGameSource(user_game_id=ug2.id, platform=platforms.STEAM, playtime_minutes=0))
    db.commit()

    unknown = db.query(UserGameSource).filter_by(user_game_id=ug1.id).one()
    never = db.query(UserGameSource).filter_by(user_game_id=ug2.id).one()
    assert unknown.playtime_minutes is None
    assert never.playtime_minutes == 0
    assert unknown.playtime_minutes != never.playtime_minutes


def test_one_game_owned_on_two_platforms_stays_one_library_entry(db):
    """The whole point of the source table: evidence multiplies, cards do not."""
    user = _user(db)
    _, ug = _owned(db, user, name="Hades")

    db.add(UserGameSource(user_game_id=ug.id, platform=platforms.STEAM, playtime_minutes=1200))
    db.add(UserGameSource(user_game_id=ug.id, platform=platforms.XBOX, playtime_minutes=300))
    db.commit()

    assert db.query(UserGame).count() == 1
    assert db.query(UserGameSource).filter_by(user_game_id=ug.id).count() == 2


def test_one_source_per_platform_per_game(db):
    user = _user(db)
    _, ug = _owned(db, user)
    db.add(UserGameSource(user_game_id=ug.id, platform=platforms.XBOX))
    db.commit()

    db.add(UserGameSource(user_game_id=ug.id, platform=platforms.XBOX))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_one_account_per_platform_per_user(db):
    user = _user(db)
    db.add(PlatformAccount(user_id=user.id, platform=platforms.XBOX, platform_user_id="2535414194451553"))
    db.commit()

    db.add(PlatformAccount(user_id=user.id, platform=platforms.XBOX, platform_user_id="another-xuid"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_same_id_can_belong_to_different_platforms(db):
    """Ids are only unique within a platform — collisions across them are fine."""
    user = _user(db)
    game, _ = _owned(db, user)
    db.add(GamePlatformRef(game_id=game.id, platform=platforms.STEAM, platform_game_id="440"))
    db.add(GamePlatformRef(game_id=game.id, platform=platforms.XBOX, platform_game_id="440"))
    db.commit()

    assert db.query(GamePlatformRef).count() == 2


def test_sync_state_is_per_account(db):
    """A failing Xbox sync must not make the Steam account look broken."""
    user = _user(db)
    db.add(PlatformAccount(
        user_id=user.id, platform=platforms.STEAM,
        platform_user_id="76561198010384944", sync_last_error=None,
    ))
    db.add(PlatformAccount(
        user_id=user.id, platform=platforms.XBOX,
        platform_user_id="2535414194451553", sync_last_error="token expired",
    ))
    db.commit()

    steam = db.query(PlatformAccount).filter_by(platform=platforms.STEAM).one()
    xbox = db.query(PlatformAccount).filter_by(platform=platforms.XBOX).one()
    assert steam.sync_last_error is None
    assert xbox.sync_last_error == "token expired"


def test_sources_go_when_the_library_entry_goes(db):
    user = _user(db)
    _, ug = _owned(db, user)
    db.add(UserGameSource(user_game_id=ug.id, platform=platforms.STEAM, playtime_minutes=10))
    db.commit()

    db.delete(ug)
    db.commit()
    assert db.query(UserGameSource).count() == 0
