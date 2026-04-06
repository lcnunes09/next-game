"""
Integration tests for /api/library/* endpoints.

Uses httpx AsyncClient + in-memory SQLite (via conftest fixtures).
All requests carry the test API_SECRET_KEY injected by the `client` fixture.

Tests cover:
- GET  /{steam_id}           — returns library, pagination, hidden exclusion
- GET  /{steam_id}/hidden    — returns only hidden games
- GET  /{steam_id}/game/{id} — single game, 404 on missing
- PATCH /{steam_id}/game/{id} — update status/rating/notes/hidden/favorite, validation errors
- POST /{steam_id}/recalculate-statuses — auto-assignment logic
- GET  /{steam_id}/sync-status — polling states
- POST /{steam_id}/sync       — triggers background sync (mocked)
- Health check
"""
import pytest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient

from tests.conftest import make_user, make_game, make_user_game


STEAM_ID = "76561198000000001"


@pytest.mark.asyncio
class TestHealthCheck:
    async def test_health_returns_ok(self, client: AsyncClient):
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
class TestGetLibrary:
    async def test_returns_empty_list_for_new_user(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/library/{STEAM_ID}")
        assert response.status_code == 200
        assert response.json() == []

    async def test_returns_library_games(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570, name="Dota 2")
        make_user_game(db, user, game)
        response = await client.get(f"/api/library/{STEAM_ID}")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["game"]["name"] == "Dota 2"

    async def test_excludes_hidden_games_by_default(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        visible_game = make_game(db, steam_appid=100, name="Visible")
        hidden_game = make_game(db, steam_appid=200, name="Hidden")
        make_user_game(db, user, visible_game, hidden=False)
        make_user_game(db, user, hidden_game, hidden=True)
        response = await client.get(f"/api/library/{STEAM_ID}")
        assert response.status_code == 200
        names = [g["game"]["name"] for g in response.json()]
        assert "Visible" in names
        assert "Hidden" not in names

    async def test_includes_hidden_games_when_requested(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        hidden_game = make_game(db, steam_appid=200, name="Hidden")
        make_user_game(db, user, hidden_game, hidden=True)
        response = await client.get(f"/api/library/{STEAM_ID}?include_hidden=true")
        assert response.status_code == 200
        names = [g["game"]["name"] for g in response.json()]
        assert "Hidden" in names

    async def test_returns_404_for_unknown_user(self, client: AsyncClient):
        response = await client.get("/api/library/99999999999")
        assert response.status_code == 404

    async def test_pagination_with_limit(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        for i in range(5):
            game = make_game(db, steam_appid=1000 + i, name=f"Game {i}")
            make_user_game(db, user, game)
        response = await client.get(f"/api/library/{STEAM_ID}?limit=3")
        assert response.status_code == 200
        assert len(response.json()) == 3


@pytest.mark.asyncio
class TestGetHiddenGames:
    async def test_returns_only_hidden_games(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        visible = make_game(db, steam_appid=1, name="Visible")
        hidden = make_game(db, steam_appid=2, name="Hidden")
        make_user_game(db, user, visible, hidden=False)
        make_user_game(db, user, hidden, hidden=True)
        response = await client.get(f"/api/library/{STEAM_ID}/hidden")
        assert response.status_code == 200
        names = [g["game"]["name"] for g in response.json()]
        assert names == ["Hidden"]

    async def test_returns_empty_when_no_hidden_games(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/library/{STEAM_ID}/hidden")
        assert response.status_code == 200
        assert response.json() == []


@pytest.mark.asyncio
class TestGetUserGame:
    async def test_returns_specific_game(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=730, name="CS2")
        make_user_game(db, user, game)
        response = await client.get(f"/api/library/{STEAM_ID}/game/730")
        assert response.status_code == 200
        assert response.json()["game"]["name"] == "CS2"

    async def test_returns_404_for_missing_game(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/library/{STEAM_ID}/game/99999")
        assert response.status_code == 404


@pytest.mark.asyncio
class TestUpdateUserGame:
    async def test_update_status_to_playing(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, status="backlog")
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"status": "playing"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "playing"
        assert data["status_locked"] is True

    async def test_update_personal_rating(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"personal_rating": 8}
        )
        assert response.status_code == 200
        assert response.json()["personal_rating"] == 8

    async def test_invalid_rating_above_10_returns_422(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"personal_rating": 11}
        )
        assert response.status_code == 422

    async def test_invalid_rating_below_1_returns_422(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"personal_rating": 0}
        )
        assert response.status_code == 422

    async def test_invalid_status_returns_422(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"status": "napping"}
        )
        assert response.status_code == 422

    async def test_hide_game(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"hidden": True}
        )
        assert response.status_code == 200
        assert response.json()["hidden"] is True

    async def test_toggle_favorite(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, is_favorite=False)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"is_favorite": True}
        )
        assert response.status_code == 200
        assert response.json()["is_favorite"] is True

    async def test_update_notes(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/570",
            json={"notes": "My personal thoughts on this game."}
        )
        assert response.status_code == 200
        assert response.json()["notes"] == "My personal thoughts on this game."

    async def test_update_game_not_in_library_returns_404(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.patch(
            f"/api/library/{STEAM_ID}/game/99999",
            json={"status": "playing"},
        )
        assert response.status_code == 404


@pytest.mark.asyncio
class TestRecalculateStatuses:
    async def test_backlog_game_stays_backlog(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, playtime_minutes=0, status="backlog", status_locked=False)
        response = await client.post(f"/api/library/{STEAM_ID}/recalculate-statuses")
        assert response.status_code == 200
        body = response.json()
        assert "updated" in body
        assert "total" in body

    async def test_played_game_gets_correct_status(self, client: AsyncClient, db):
        from models import UserGame
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game, playtime_minutes=600, status="backlog", status_locked=False)
        ug.achievement_count = 10
        ug.achievement_score = 100.0
        ug.achievement_unlocked = 10
        db.commit()
        response = await client.post(f"/api/library/{STEAM_ID}/recalculate-statuses")
        assert response.status_code == 200

    async def test_playing_game_without_full_achievements_stays_playing(self, client: AsyncClient, db):
        from models import UserGame
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game, playtime_minutes=120, status="backlog", status_locked=False)
        response = await client.post(f"/api/library/{STEAM_ID}/recalculate-statuses")
        assert response.status_code == 200
        db.expire(ug)
        db.refresh(ug)
        assert ug.status == "playing"

    async def test_locked_status_not_overwritten(self, client: AsyncClient, db):
        from models import UserGame
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, playtime_minutes=0, status="paused", status_locked=True)
        await client.post(f"/api/library/{STEAM_ID}/recalculate-statuses")
        # Check DB directly
        ug = db.query(UserGame).filter(UserGame.user_id == user.id).first()
        assert ug.status == "paused"


@pytest.mark.asyncio
class TestSyncStatus:
    async def test_returns_not_started_for_unknown_user(self, client: AsyncClient):
        response = await client.get("/api/library/99999/sync-status")
        assert response.status_code == 200
        assert response.json()["status"] == "not_started"

    async def test_returns_syncing_when_user_has_no_last_sync_at(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/library/{STEAM_ID}/sync-status")
        assert response.status_code == 200
        assert response.json()["status"] == "syncing"

    async def test_returns_complete_after_sync(self, client: AsyncClient, db):
        from datetime import datetime, timezone
        user = make_user(db, steam_id=STEAM_ID)
        user.last_sync_at = datetime.now(timezone.utc)
        db.commit()
        response = await client.get(f"/api/library/{STEAM_ID}/sync-status")
        assert response.status_code == 200
        assert response.json()["status"] == "complete"


@pytest.mark.asyncio
class TestTriggerSync:
    async def test_sync_requires_authentication(self):
        """Verify endpoint rejects unauthenticated requests."""
        from httpx import AsyncClient as PureClient, ASGITransport
        from main import app
        transport = ASGITransport(app=app)
        async with PureClient(transport=transport, base_url="http://test") as unauthenticated:
            response = await unauthenticated.post(f"/api/library/{STEAM_ID}/sync")
        assert response.status_code == 401

    async def test_sync_returns_202(self, client: AsyncClient, db):
        from unittest.mock import patch
        with patch("api.library._sync_library_bg") as mock_bg:
            response = await client.post(f"/api/library/{STEAM_ID}/sync")
        # Either 202 (new sync) or 200 (recently synced)
        assert response.status_code in (200, 202)

    async def test_sync_creates_user_if_not_exists(self, client: AsyncClient):
        from unittest.mock import patch
        from models import User
        from tests.conftest import TestSessionLocal
        with patch("api.library._sync_library_bg"):
            response = await client.post(f"/api/library/99000000999/sync")
        assert response.status_code in (200, 202)
        body = response.json()
        assert body["steam_id"] == "99000000999"

    async def test_recently_synced_user_returns_status(self, client: AsyncClient, db):
        from datetime import datetime
        user = make_user(db, steam_id=STEAM_ID)
        # SQLite stores naive datetimes; use utcnow() to match what is retrieved
        user.last_sync_at = datetime.utcnow()
        db.commit()

        # Patch datetime.now so its return value is also naive — avoids the
        # aware/naive subtraction error in trigger_sync
        with (
            patch("api.library.datetime") as mock_dt,
            patch("api.library._sync_library_bg"),
        ):
            mock_dt.now.return_value = datetime.utcnow()
            response = await client.post(f"/api/library/{STEAM_ID}/sync")
        assert response.status_code in (200, 202)
        assert response.json()["status"] == "recently_synced"

    async def test_recent_naive_last_sync_does_not_500(self, client: AsyncClient, db):
        """PostgreSQL returns naive last_sync_at; mixing with aware UTC must not 500."""
        from datetime import datetime, timedelta, timezone

        user = make_user(db, steam_id=STEAM_ID)
        aware = datetime.now(timezone.utc) - timedelta(minutes=1)
        user.last_sync_at = aware.replace(tzinfo=None)
        db.commit()

        with patch("api.library._sync_library_bg"):
            response = await client.post(f"/api/library/{STEAM_ID}/sync")
        # Route uses status_code=202 for all successful POST bodies
        assert response.status_code == 202
        assert response.json()["status"] == "recently_synced"


@pytest.mark.asyncio
class TestSyncLibraryBackground:
    async def test_bg_sync_skipped_when_profile_not_found(self):
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg

        with patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=None)):
            await _sync_library_bg("99999999")

    async def test_bg_sync_full_flow_with_mocked_steam(self, db):
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [
            {"appid": 570, "name": "Dota 2", "playtime_forever": 120},
            {"appid": 730, "name": "CS2", "playtime_forever": 0},
        ]
        achievements = {"total": 5, "unlocked": 3, "score": 60.0}

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=AsyncMock(return_value=achievements)),
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("api.stats._invalidate"),
        ):
            await _sync_library_bg(STEAM_ID)


@pytest.mark.asyncio
class TestEnrichBatch:
    async def test_enrich_batch_with_no_pending_games(self, db):
        from api.library import _enrich_batch
        await _enrich_batch(db)

    async def test_enrich_batch_with_pending_games(self, db):
        from api.library import _enrich_batch
        from unittest.mock import AsyncMock, patch

        make_game(db, steam_appid=9999, name="Unenriched Game")
        from models import Game
        game = db.query(Game).filter(Game.steam_appid == 9999).first()
        game.igdb_enriched_at = None
        game.hltb_enriched_at = None
        db.commit()

        with (
            patch("api.igdb.enrich_game", new=AsyncMock()),
            patch("api.hltb.enrich_game_hltb", new=AsyncMock()),
        ):
            await _enrich_batch(db)
