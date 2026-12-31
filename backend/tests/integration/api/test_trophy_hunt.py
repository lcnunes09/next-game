"""Integration tests for orthogonal Trophy Hunt API fields and active_hunts."""
from httpx import AsyncClient

from models import UserGame, UserGameAchievement, UserGameSource
from tests.conftest import make_game, make_user, make_user_game


def _add_source(
    db,
    user_game: UserGame,
    platform: str,
    *,
    achievements_unlocked: int = 0,
    achievements_total: int = 0,
    completion_pct: float = 0.0,
) -> UserGameSource:
    source = UserGameSource(
        user_game_id=user_game.id,
        platform=platform,
        format="digital",
        achievements_unlocked=achievements_unlocked,
        achievements_total=achievements_total,
        completion_pct=completion_pct,
    )
    db.add(source)
    db.flush()
    return source


def _add_achievement(
    db,
    source: UserGameSource,
    external_key: str,
    *,
    unlocked: bool = True,
    is_base_game: bool = True,
) -> UserGameAchievement:
    ach = UserGameAchievement(
        user_game_source_id=source.id,
        external_key=external_key,
        name=external_key,
        unlocked=unlocked,
        is_base_game=is_base_game,
    )
    db.add(ach)
    db.flush()
    return ach


class TestTrophyHuntPatch:
    async def test_enabling_without_goal_defaults_to_full_and_preserves_status(
        self, client: AsyncClient, db
    ):
        user = make_user(db)
        cases = [
            (101, "Played Game", "played", True),
            (102, "Playing Game", "playing", False),
            (103, "Paused Game", "paused", True),
        ]
        games = []
        for appid, name, status, locked in cases:
            g = make_game(db, steam_appid=appid, name=name)
            make_user_game(db, user, g, status=status, status_locked=locked)
            games.append((g, status, locked))
        db.commit()

        for g, expected_status, expected_locked in games:
            resp = await client.patch(
                f"/api/library/game/{g.id}",
                json={"trophy_hunting": True},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["trophy_hunting"] is True
            assert body["trophy_hunt_goal"] == "full"
            assert body["status"] == expected_status
            assert body["status_locked"] is expected_locked

    async def test_enabling_with_base_and_switching_goals(
        self, client: AsyncClient, db
    ):
        user = make_user(db)
        game = make_game(db, steam_appid=201, name="Ghost of Tsushima")
        make_user_game(db, user, game, status="played", status_locked=True)
        db.commit()

        resp = await client.patch(
            f"/api/library/game/{game.id}",
            json={"trophy_hunting": True, "trophy_hunt_goal": "base"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["trophy_hunting"] is True
        assert body["trophy_hunt_goal"] == "base"
        assert body["status"] == "played"

        # Switching goal while already hunting
        resp2 = await client.patch(
            f"/api/library/game/{game.id}",
            json={"trophy_hunt_goal": "full"},
        )
        assert resp2.status_code == 200
        body2 = resp2.json()
        assert body2["trophy_hunting"] is True
        assert body2["trophy_hunt_goal"] == "full"
        assert body2["status"] == "played"

        # Switching back to base while sending trophy_hunting=True without goal preserves existing goal
        resp3 = await client.patch(
            f"/api/library/game/{game.id}",
            json={"trophy_hunting": True, "trophy_hunt_goal": "base"},
        )
        assert resp3.status_code == 200
        assert resp3.json()["trophy_hunt_goal"] == "base"

        resp4 = await client.patch(
            f"/api/library/game/{game.id}",
            json={"trophy_hunting": True},
        )
        assert resp4.status_code == 200
        assert resp4.json()["trophy_hunt_goal"] == "base"

    async def test_disabling_clears_goal(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=202, name="Elden Ring")
        make_user_game(db, user, game, status="played", status_locked=True)
        db.commit()

        on_resp = await client.patch(
            f"/api/library/game/{game.id}",
            json={"trophy_hunting": True, "trophy_hunt_goal": "base"},
        )
        assert on_resp.status_code == 200

        off_resp = await client.patch(
            f"/api/library/game/{game.id}",
            json={"trophy_hunting": False, "trophy_hunt_goal": "base"},
        )
        assert off_resp.status_code == 200
        body = off_resp.json()
        assert body["trophy_hunting"] is False
        assert body["trophy_hunt_goal"] is None

    async def test_sending_goal_while_not_hunting_normalizes_to_none(
        self, client: AsyncClient, db
    ):
        user = make_user(db)
        game = make_game(db, steam_appid=203, name="Hades")
        make_user_game(db, user, game, status="playing")
        db.commit()

        resp = await client.patch(
            f"/api/library/game/{game.id}",
            json={"trophy_hunt_goal": "base"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["trophy_hunting"] is False
        assert body["trophy_hunt_goal"] is None

    async def test_invalid_goal_returns_422(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=204, name="Celeste")
        make_user_game(db, user, game, status="playing")
        db.commit()

        for bad_goal in ("platinum", "dlc", ""):
            resp = await client.patch(
                f"/api/library/game/{game.id}",
                json={"trophy_hunting": True, "trophy_hunt_goal": bad_goal},
            )
            assert resp.status_code == 422

    async def test_unauthenticated_returns_401(self):
        from httpx import ASGITransport
        from main import app

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
            resp = await anon.patch(
                "/api/library/game/1",
                json={"trophy_hunting": True},
            )
        assert resp.status_code == 401

    async def test_cross_user_patch_returns_404(self, client: AsyncClient, db):
        make_user(db)
        other = make_user(db, steam_id="76561198000000099")
        other_game = make_game(db, steam_appid=99998, name="Other User Game")
        make_user_game(db, other, other_game, status="played")
        db.commit()

        resp = await client.patch(
            f"/api/library/game/{other_game.id}",
            json={"trophy_hunting": True},
        )
        assert resp.status_code == 404


class TestActiveTrophyHuntsHub:
    async def test_empty_active_hunts_when_none_flagged(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=301, name="Plain Game")
        ug = make_user_game(db, user, game, status="playing")
        _add_source(db, ug, "steam", achievements_unlocked=5, achievements_total=10, completion_pct=50.0)
        db.commit()

        resp = await client.get("/api/achievements/hub")
        assert resp.status_code == 200
        assert resp.json()["active_hunts"] == []

    async def test_returns_sorted_closest_to_100_respects_goal_platform_hidden_and_user(
        self, client: AsyncClient, db
    ):
        user = make_user(db)
        other = make_user(db, steam_id="76561198000000077")

        # 1) PlayStation game with base goal: base 3/4 (75%, 1 left), overall 3/10 (30%)
        g_ps = make_game(db, steam_appid=None, name="Ghost of Tsushima")
        ug_ps = make_user_game(db, user, g_ps, status="played", status_locked=True)
        ug_ps.trophy_hunting = True
        ug_ps.trophy_hunt_goal = "base"
        src_ps = _add_source(db, ug_ps, "ps5", achievements_unlocked=3, achievements_total=10, completion_pct=30.0)
        for i in range(3):
            _add_achievement(db, src_ps, f"base_done_{i}", unlocked=True, is_base_game=True)
        _add_achievement(db, src_ps, "base_left_1", unlocked=False, is_base_game=True)
        for i in range(6):
            _add_achievement(db, src_ps, f"dlc_left_{i}", unlocked=False, is_base_game=False)

        # 2) Steam game with full goal: 9/10 (90%, 1 left) -> should rank ABOVE 75%
        g_steam = make_game(db, steam_appid=401, name="Hollow Knight")
        ug_steam = make_user_game(db, user, g_steam, status="played")
        ug_steam.trophy_hunting = True
        ug_steam.trophy_hunt_goal = "full"
        _add_source(db, ug_steam, "steam", achievements_unlocked=9, achievements_total=10, completion_pct=90.0)

        # 3) Xbox game with full goal: 5/10 (50%, 5 left)
        g_xbox = make_game(db, steam_appid=None, name="Halo Infinite")
        ug_xbox = make_user_game(db, user, g_xbox, status="paused")
        ug_xbox.trophy_hunting = True
        ug_xbox.trophy_hunt_goal = "full"
        _add_source(db, ug_xbox, "xbox", achievements_unlocked=5, achievements_total=10, completion_pct=50.0)

        # 4) Hidden hunted game -> excluded
        g_hidden = make_game(db, steam_appid=402, name="Hidden Hunt")
        ug_hidden = make_user_game(db, user, g_hidden, status="playing", hidden=True)
        ug_hidden.trophy_hunting = True
        ug_hidden.trophy_hunt_goal = "full"
        _add_source(db, ug_hidden, "steam", achievements_unlocked=9, achievements_total=10, completion_pct=90.0)

        # 5) Other user's hunted game -> excluded
        g_other = make_game(db, steam_appid=403, name="Other User Hunt")
        ug_other = make_user_game(db, other, g_other, status="playing")
        ug_other.trophy_hunting = True
        ug_other.trophy_hunt_goal = "full"
        _add_source(db, ug_other, "steam", achievements_unlocked=10, achievements_total=10, completion_pct=100.0)

        # 6) Non-hunted game -> excluded
        g_plain = make_game(db, steam_appid=404, name="Not Hunted")
        ug_plain = make_user_game(db, user, g_plain, status="playing")
        _add_source(db, ug_plain, "steam", achievements_unlocked=9, achievements_total=10, completion_pct=90.0)

        db.commit()

        # Unfiltered
        resp = await client.get("/api/achievements/hub")
        assert resp.status_code == 200
        hunts = resp.json()["active_hunts"]
        assert [h["name"] for h in hunts] == ["Hollow Knight", "Ghost of Tsushima", "Halo Infinite"]

        assert hunts[0]["platform"] == "steam"
        assert hunts[0]["trophy_hunt_goal"] == "full"
        assert hunts[0]["completion_pct"] == 90.0
        assert hunts[0]["remaining_count"] == 1

        assert hunts[1]["platform"] == "playstation"
        assert hunts[1]["console_platform"] == "ps5"
        assert hunts[1]["trophy_hunt_goal"] == "base"
        assert hunts[1]["completion_pct"] == 75.0
        assert hunts[1]["remaining_count"] == 1
        assert hunts[1]["base_unlocked"] == 3
        assert hunts[1]["base_total"] == 4
        assert hunts[1]["dlc_unlocked"] == 0
        assert hunts[1]["dlc_total"] == 6

        assert hunts[2]["platform"] == "xbox"
        assert hunts[2]["trophy_hunt_goal"] == "full"
        assert hunts[2]["completion_pct"] == 50.0
        assert hunts[2]["remaining_count"] == 5

        # Platform-filtered
        ps_resp = await client.get("/api/achievements/hub?platform=playstation")
        assert ps_resp.status_code == 200
        ps_hunts = ps_resp.json()["active_hunts"]
        assert [h["name"] for h in ps_hunts] == ["Ghost of Tsushima"]

    async def test_hub_unauthenticated_returns_401(self):
        from httpx import ASGITransport
        from main import app

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
            resp = await anon.get("/api/achievements/hub")
        assert resp.status_code == 401
