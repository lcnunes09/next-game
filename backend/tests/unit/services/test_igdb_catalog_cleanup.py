"""
Catalog cleanup must never delete games someone owns.

Regression: the cleanup swept every row in `games`, including library entries.
A freshly synced Steam library has no genres until IGDB enrichment runs, so the
"insufficient metadata" rule deleted most of the user's library — and cascaded
into user_games, wiping playtime, status and ratings.
"""
from models import Game, User, UserGame
from services.igdb_catalog import _cleanup_unwanted_games


def _game(db, name, **kwargs):
    game = Game(name=name, **kwargs)
    db.add(game)
    db.flush()
    return game


def test_keeps_library_games_that_have_no_genres(db):
    user = User(steam_id="76561198010384944")
    db.add(user)
    db.flush()

    owned = _game(db, "Freshly Synced Game", steam_appid=440, genres=None)
    db.add(UserGame(user_id=user.id, game_id=owned.id, playtime_minutes=120))
    db.commit()

    deleted = _cleanup_unwanted_games(db)

    assert deleted == 0
    assert db.query(Game).filter(Game.id == owned.id).first() is not None
    assert db.query(UserGame).filter(UserGame.game_id == owned.id).first() is not None


def test_keeps_library_dlc(db):
    """Owning it is what matters — not whether the catalog would want it."""
    user = User(steam_id="76561198010384944")
    db.add(user)
    db.flush()

    dlc = _game(db, "Owned DLC", steam_appid=441, category=1, genres=["Shooter"])
    db.add(UserGame(user_id=user.id, game_id=dlc.id))
    db.commit()

    _cleanup_unwanted_games(db)

    assert db.query(Game).filter(Game.id == dlc.id).first() is not None


def test_still_removes_unowned_catalog_junk(db):
    keep_id = _game(db, "Good Catalog Game", genres=["RPG"], category=0).id
    no_genres_id = _game(db, "No Genres", genres=[], category=0).id
    dlc_id = _game(db, "Catalog DLC", genres=["RPG"], category=1).id
    adult_id = _game(db, "Adult Game", genres=["RPG"], category=0, themes=["Erotic"]).id
    db.commit()

    deleted = _cleanup_unwanted_games(db)

    assert deleted == 3
    remaining = {g.id for g in db.query(Game).all()}
    assert keep_id in remaining
    assert no_genres_id not in remaining
    assert dlc_id not in remaining
    assert adult_id not in remaining
