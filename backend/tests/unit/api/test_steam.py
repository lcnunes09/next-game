"""
Unit tests for api/steam.py

Tests cover:
- upsert_user:  creates a new user or updates an existing one
- upsert_game:  creates a new game or updates an existing one
- upsert_user_game: creates/updates with auto-status assignment (backlog/played/playing)
- fetch_owned_games:    HTTP client mocked via respx
- fetch_player_summary: HTTP client mocked via respx
- fetch_achievements:   HTTP client mocked via respx (success, rate-limit 429, network error)
"""
import pytest
import respx
import httpx
from unittest.mock import patch, AsyncMock

from tests.conftest import make_user, make_game, make_user_game
from api.steam import (
    upsert_user,
    upsert_game,
    upsert_user_game,
    fetch_owned_games,
    fetch_player_summary,
    fetch_achievements,
    STEAM_API_BASE,
    _EMPTY_ACH,
)


STEAM_ID = "76561198000000001"


# ── upsert_user ───────────────────────────────────────────────────────────────

class TestUpsertUser:
    def test_creates_new_user(self, db):
        from models import User
        profile = {"personaname": "NewGamer", "avatarfull": "http://img", "profileurl": "http://profile"}
        user = upsert_user(db, STEAM_ID, profile)
        assert user.steam_id == STEAM_ID
        assert user.display_name == "NewGamer"
        assert db.query(User).filter(User.steam_id == STEAM_ID).count() == 1

    def test_updates_existing_user(self, db):
        existing = make_user(db, steam_id=STEAM_ID, name="OldName")
        profile = {"personaname": "NewName", "avatarfull": "http://newimg", "profileurl": "http://newprofile"}
        updated = upsert_user(db, STEAM_ID, profile)
        assert updated.id == existing.id
        assert updated.display_name == "NewName"
        assert updated.avatar_url == "http://newimg"


# ── upsert_game ───────────────────────────────────────────────────────────────

class TestUpsertGame:
    def test_creates_new_game(self, db):
        from models import Game
        steam_game = {"appid": 730, "name": "CS2", "img_icon_url": "abc123"}
        game = upsert_game(db, steam_game)
        assert game.steam_appid == 730
        assert game.name == "CS2"
        assert db.query(Game).filter(Game.steam_appid == 730).count() == 1

    def test_updates_existing_game_name(self, db):
        existing = make_game(db, steam_appid=730, name="CS:GO")
        steam_game = {"appid": 730, "name": "CS2"}
        updated = upsert_game(db, steam_game)
        assert updated.id == existing.id
        assert updated.name == "CS2"

    def test_sets_header_image_url(self, db):
        steam_game = {"appid": 400, "name": "Portal"}
        game = upsert_game(db, steam_game)
        assert "400" in game.header_image
        assert game.header_image.startswith("https://")

    def test_sets_capsule_image_when_icon_url_present(self, db):
        steam_game = {"appid": 400, "name": "Portal", "img_icon_url": "icon_hash"}
        game = upsert_game(db, steam_game)
        assert game.capsule_image is not None
        assert "icon_hash" in game.capsule_image


# ── upsert_user_game ──────────────────────────────────────────────────────────

class TestUpsertUserGame:
    def test_creates_new_user_game(self, db):
        from models import UserGame
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 0, "playtime_2weeks": 0}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}

        ug = upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.user_id == user.id
        assert ug.game_id == game.id
        assert db.query(UserGame).filter(UserGame.user_id == user.id).count() == 1

    def test_auto_status_backlog_for_zero_playtime(self, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 0}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}

        ug = upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.status == "backlog"

    def test_auto_status_playing_for_partial_completion(self, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 120}
        achievements = {"total": 20, "unlocked": 10, "score": 50.0}

        ug = upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.status == "playing"

    def test_auto_status_played_for_100_percent_achievements(self, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 600}
        achievements = {"total": 50, "unlocked": 50, "score": 100.0}

        ug = upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.status == "played"

    def test_locked_status_not_overwritten(self, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        existing_ug = make_user_game(db, user, game, status="abandoned", status_locked=True)

        steam_game = {"appid": 570, "playtime_forever": 0}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}
        ug = upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.status == "abandoned"

    def test_sets_last_played_from_rtime(self, db):
        from datetime import datetime
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 60, "rtime_last_played": 1700000000}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}

        ug = upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.last_played is not None


# ── fetch_owned_games ─────────────────────────────────────────────────────────

class TestFetchOwnedGames:
    @respx.mock
    async def test_returns_games_list(self):
        url = f"{STEAM_API_BASE}/IPlayerService/GetOwnedGames/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "response": {
                "games": [
                    {"appid": 570, "name": "Dota 2", "playtime_forever": 100},
                    {"appid": 730, "name": "CS2", "playtime_forever": 0},
                ]
            }
        }))
        games = await fetch_owned_games(STEAM_ID)
        assert len(games) == 2
        assert games[0]["appid"] == 570

    @respx.mock
    async def test_returns_empty_list_when_no_games(self):
        url = f"{STEAM_API_BASE}/IPlayerService/GetOwnedGames/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={"response": {}}))
        games = await fetch_owned_games(STEAM_ID)
        assert games == []


# ── fetch_player_summary ──────────────────────────────────────────────────────

class TestFetchPlayerSummary:
    @respx.mock
    async def test_returns_player_profile(self):
        url = f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "response": {
                "players": [{"steamid": STEAM_ID, "personaname": "Gamer", "avatarfull": "http://img"}]
            }
        }))
        profile = await fetch_player_summary(STEAM_ID)
        assert profile is not None
        assert profile["personaname"] == "Gamer"

    @respx.mock
    async def test_returns_none_when_player_not_found(self):
        url = f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/"
        respx.get(url).mock(return_value=httpx.Response(200, json={"response": {"players": []}}))
        profile = await fetch_player_summary(STEAM_ID)
        assert profile is None


# ── fetch_achievements ────────────────────────────────────────────────────────

class TestFetchAchievements:
    @respx.mock
    async def test_returns_achievement_stats(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        achievements_data = [
            {"achieved": 1, "apiname": "ACH_1"},
            {"achieved": 1, "apiname": "ACH_2"},
            {"achieved": 0, "apiname": "ACH_3"},
        ]
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": achievements_data}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result["total"] == 3
        assert result["unlocked"] == 2
        assert abs(result["score"] - 66.67) < 0.1

    @respx.mock
    async def test_returns_empty_when_game_has_no_achievements(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": False}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result == _EMPTY_ACH

    @respx.mock
    async def test_returns_empty_on_rate_limit_429(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(429))

        with patch("asyncio.sleep", new=AsyncMock()):
            result = await fetch_achievements(STEAM_ID, 570)

        assert result == _EMPTY_ACH

    @respx.mock
    async def test_returns_empty_on_network_error(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(side_effect=httpx.ConnectError("connection refused"))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result == _EMPTY_ACH

    @respx.mock
    async def test_returns_zero_score_for_zero_total_achievements(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": []}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result["total"] == 0
        assert result["score"] == 0.0
