"""
Folding duplicate game rows together.

The case this exists for: an Xbox title you own is matched to an IGDB record the
discover catalog already holds. Two rows for one game means the catalog keeps
offering you a game you own, because "already in your library" is a join on
game_id.
"""
import platforms
from models import Game, GamePlatformRef, Recommendation, UserGame, UserGameSource, UserWishlist
from services import game_merge, library_rollup
from tests.conftest import make_user


def _catalog_game(db, igdb_id=305152, name="Clair Obscur: Expedition 33"):
    game = Game(name=name, igdb_id=igdb_id, genres=["Role-playing (RPG)"])
    db.add(game)
    db.flush()
    return game


def _owned_xbox_game(db, user, name="Clair Obscur: Expedition 33"):
    game = Game(name=name, genres=["Role playing"])
    db.add(game)
    db.flush()
    db.add(GamePlatformRef(game_id=game.id, platform=platforms.XBOX, platform_game_id="777"))
    entry = UserGame(user_id=user.id, game_id=game.id)
    db.add(entry)
    db.flush()
    library_rollup.upsert_source(db, entry, platforms.XBOX, playtime_minutes=1888)
    return game, entry


def test_the_owned_entry_moves_onto_the_catalog_row(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(Game).count() == 1
    entry = db.query(UserGame).one()
    assert entry.game_id == catalog.id
    assert db.query(UserGameSource).one().playtime_minutes == 1888


def test_the_platform_id_follows_the_game(db):
    """Otherwise the next sync would create the duplicate all over again."""
    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    ref = db.query(GamePlatformRef).one()
    assert ref.game_id == catalog.id
    assert ref.platform_game_id == "777"


def test_a_status_the_user_set_by_hand_survives(db):
    """A sync may never overwrite a manual status, and a merge is no different."""
    user = make_user(db)
    catalog = _catalog_game(db)
    surviving = UserGame(user_id=user.id, game_id=catalog.id, status="backlog")
    db.add(surviving)

    owned, losing = _owned_xbox_game(db, user)
    losing.status = "abandoned"
    losing.status_locked = True
    losing.personal_rating = 9
    losing.is_favorite = True
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    entry = db.query(UserGame).one()
    assert entry.status == "abandoned"
    assert entry.status_locked is True
    assert entry.personal_rating == 9
    assert entry.is_favorite is True


def test_sources_from_both_rows_end_up_on_one_entry(db):
    """Owning it on two platforms should leave one entry with two sources."""
    user = make_user(db)
    catalog = _catalog_game(db)
    steam_entry = UserGame(user_id=user.id, game_id=catalog.id)
    db.add(steam_entry)
    db.flush()
    library_rollup.upsert_source(db, steam_entry, platforms.STEAM, playtime_minutes=600)

    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(UserGame).count() == 1
    platforms_present = {s.platform for s in db.query(UserGameSource).all()}
    assert platforms_present == {platforms.STEAM, platforms.XBOX}


def test_recommendations_and_wishlist_do_not_break(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.add(Recommendation(user_id=user.id, game_id=owned.id, score=0.9,
                          steam_appid=1145360, name=owned.name))
    db.add(UserWishlist(user_id=user.id, game_id=owned.id))
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(Recommendation).one().game_id == catalog.id
    assert db.query(UserWishlist).one().game_id == catalog.id


def test_the_winner_takes_details_it_was_missing(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    catalog.header_image = None
    owned, _ = _owned_xbox_game(db, user)
    owned.header_image = "https://example.invalid/cover.jpg"
    owned.release_year = 2026
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    survivor = db.query(Game).one()
    assert survivor.header_image.endswith("cover.jpg")
    assert survivor.release_year == 2026
    # but keeps its own better genres
    assert survivor.genres == ["Role-playing (RPG)"]


def test_merging_a_game_with_itself_is_a_no_op(db):
    catalog = _catalog_game(db)
    db.commit()
    assert game_merge.merge(db, loser=catalog, winner=catalog).id == catalog.id
    assert db.query(Game).count() == 1
