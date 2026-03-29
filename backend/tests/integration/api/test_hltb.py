"""
Integration tests for /internal/hltb/* endpoints.

Tests cover:
- POST /internal/hltb/enrich/{steam_appid} — enriches a single game, 404 on unknown
- POST /internal/hltb/enrich-all          — bulk enrich unenriched games
- fetch_hltb_times / enrich_game_hltb     — unit-level behaviour
"""
import pytest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient

from tests.conftest import UNKNOWN_STEAM_APPID, make_game


@pytest.mark.asyncio
class TestEnrichHltbEndpoint:
    async def test_returns_404_for_unknown_game(self, client: AsyncClient):
        response = await client.post(f"/internal/hltb/enrich/{UNKNOWN_STEAM_APPID}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Game not found"

    async def test_enriches_game_with_hltb_data(self, client: AsyncClient, db):
        make_game(db, steam_appid=400, name="Hollow Knight")

        with patch(
            "api.hltb.fetch_hltb_times",
            new=AsyncMock(return_value={"hltb_main": 25.0, "hltb_extra": 40.0, "hltb_completionist": 55.0}),
        ):
            response = await client.post("/internal/hltb/enrich/400")

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["steam_appid"] == 400
        assert data["hltb_main"] == 25.0
        assert data["hltb_extra"] == 40.0

    async def test_handles_game_with_no_hltb_match(self, client: AsyncClient, db):
        make_game(db, steam_appid=401, name="Obscure Game")

        with patch("api.hltb.fetch_hltb_times", new=AsyncMock(return_value={})):
            response = await client.post("/internal/hltb/enrich/401")

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert data["hltb_main"] is None


@pytest.mark.asyncio
class TestEnrichAllHltb:
    async def test_enriches_unenriched_games(self, client: AsyncClient, db):
        make_game(db, steam_appid=500, name="Game A")
        make_game(db, steam_appid=501, name="Game B")

        with patch(
            "api.hltb.fetch_hltb_times",
            new=AsyncMock(return_value={"hltb_main": 10.0}),
        ):
            response = await client.post("/internal/hltb/enrich-all")

        assert response.status_code == 200
        data = response.json()
        assert "enriched" in data
        assert data["enriched"] >= 2

    async def test_returns_zero_when_all_games_already_enriched(self, client: AsyncClient):
        response = await client.post("/internal/hltb/enrich-all")
        assert response.status_code == 200
        assert response.json()["enriched"] == 0


@pytest.mark.asyncio
class TestFetchHltbTimes:
    async def test_returns_empty_on_no_results(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Nonexistent Game XYZ")

        assert result == {}

    async def test_returns_empty_when_similarity_too_low(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        low_sim = MagicMock()
        low_sim.similarity = 0.5
        low_sim.main_story = 10.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[low_sim])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Obscure Game")

        assert result == {}

    async def test_returns_times_for_good_match(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        good_match = MagicMock()
        good_match.similarity = 0.95
        good_match.main_story = 20.0
        good_match.main_extra = 35.0
        good_match.completionist = 50.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[good_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Elden Ring")

        assert result["hltb_main"] == 20.0
        assert result["hltb_extra"] == 35.0
        assert result["hltb_completionist"] == 50.0
