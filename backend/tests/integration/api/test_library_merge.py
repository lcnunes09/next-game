"""Integration tests for POST /api/library/merge (specs/manual-game-merge.md)."""
from models import Game, UserGame, UserGameSource
from tests.conftest import make_game, make_user, make_user_game


def _add_source(db, ug, platform, platform_game_id, playtime=0, unlocked=0, total=0):
    source = UserGameSource(
        user_game_id=ug.id,
        platform=platform,
        platform_game_id=platform_game_id,
        playtime_minutes=playtime,
        achievements_unlocked=unlocked,
        achievements_total=total,
    )
    db.add(source)
    db.commit()
    return source


class TestMergeLibraryGames:
    async def test_rejects_merging_game_into_itself(self, client, db):
        user = make_user(db)
        game = make_game(db, name="Self Game")
        make_user_game(db, user, game)

        resp = await client.post(
            "/api/library/merge",
            json={"loser_game_id": game.id, "winner_game_id": game.id},
        )
        assert resp.status_code == 400

    async def test_returns_404_when_game_not_in_library(self, client, db):
        user = make_user(db)
        a = make_game(db, name="Owned")
        b = make_game(db, name="Not Owned", steam_appid=None)
        make_user_game(db, user, a)

        resp = await client.post(
            "/api/library/merge",
            json={"loser_game_id": b.id, "winner_game_id": a.id},
        )
        assert resp.status_code == 404

    async def test_merges_two_entries_and_combines_sources(self, client, db):
        user = make_user(db)
        winner = make_game(db, name="Mass Effect", steam_appid=None, igdb_id=73)
        loser = make_game(db, name="Legendary Edition", steam_appid=None, igdb_id=None)
        w_ug = make_user_game(db, user, winner, playtime_minutes=1200)
        l_ug = make_user_game(db, user, loser, playtime_minutes=0)
        w_ug.achievement_unlocked, w_ug.achievement_count = 1, 11
        l_ug.achievement_unlocked, l_ug.achievement_count = 12, 35
        db.commit()
        _add_source(db, w_ug, "ps4", "CUSA00001", playtime=1200, unlocked=1, total=11)
        _add_source(db, l_ug, "xbox", "XBOX00001", playtime=0, unlocked=12, total=35)

        resp = await client.post(
            "/api/library/merge",
            json={"loser_game_id": loser.id, "winner_game_id": winner.id},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["game"]["id"] == winner.id
        assert db.query(Game).filter(Game.id == loser.id).first() is None
        assert db.query(UserGame).filter(UserGame.user_id == user.id).count() == 1

    async def test_returns_409_on_same_platform_conflict_unless_confirmed(self, client, db):
        user = make_user(db)
        winner = make_game(db, name="Mass Effect", steam_appid=None, igdb_id=73)
        loser = make_game(db, name="Legendary Edition: Mass Effect", steam_appid=None, igdb_id=None)
        w_ug = make_user_game(db, user, winner, playtime_minutes=1193)
        l_ug = make_user_game(db, user, loser, playtime_minutes=0)
        w_ug.achievement_unlocked, w_ug.achievement_count = 1, 11
        l_ug.achievement_unlocked, l_ug.achievement_count = 12, 35
        db.commit()
        _add_source(db, w_ug, "ps4", "NPWR11111_00", playtime=1193, unlocked=1, total=11)
        _add_source(db, l_ug, "ps4", "NPWR22222_00", playtime=0, unlocked=12, total=35)

        blocked = await client.post(
            "/api/library/merge",
            json={"loser_game_id": loser.id, "winner_game_id": winner.id},
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "same_platform_conflict"
        assert db.query(Game).filter(Game.id == loser.id).first() is not None

        allowed = await client.post(
            "/api/library/merge",
            json={
                "loser_game_id": loser.id,
                "winner_game_id": winner.id,
                "allow_same_platform_conflict": True,
            },
        )
        assert allowed.status_code == 200
        assert allowed.json()["game"]["id"] == winner.id
        assert allowed.json()["achievement_unlocked"] == 12
        assert allowed.json()["achievement_count"] == 35
        assert db.query(Game).filter(Game.id == loser.id).first() is None
        assert db.query(UserGame).filter(UserGame.user_id == user.id).count() == 1
