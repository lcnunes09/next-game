"""
Integration tests for /api/recommendations/* endpoints.

Tests cover:
- GET  /{steam_id}           — returns stored recommendations
- POST /{steam_id}/refresh   — triggers refresh pipeline (mocked)
- GET  /{steam_id}/refresh-status — polling
- GET  /{steam_id}/{appid}/explanation — fetch/generate AI explanation
- 404 behavior for unknown users
"""
import pytest
from unittest.mock import patch
from httpx import AsyncClient
from datetime import datetime, timezone

from tests.conftest import make_user, make_game, make_user_game


STEAM_ID = "76561198000000001"


def _make_recommendation(db, user, game, score=0.85):
    from models import Recommendation
    rec = Recommendation(
        user_id=user.id,
        game_id=game.id,
        steam_appid=game.steam_appid,
        name=game.name,
        score=score,
        content_score=score,
        als_score=0.0,
        generated_at=datetime.now(timezone.utc),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


@pytest.mark.asyncio
class TestGetRecommendations:
    async def test_returns_404_for_unknown_user(self, client: AsyncClient):
        response = await client.get("/api/recommendations/99999999")
        assert response.status_code == 404

    async def test_returns_empty_list_for_user_with_no_recs(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/recommendations/{STEAM_ID}")
        assert response.status_code == 200
        assert response.json() == []

    async def test_returns_stored_recommendations(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570, name="Dota 2")
        _make_recommendation(db, user, game, score=0.9)
        response = await client.get(f"/api/recommendations/{STEAM_ID}")
        assert response.status_code == 200
        recs = response.json()
        assert len(recs) == 1
        assert recs[0]["steam_appid"] == 570
        assert recs[0]["score"] == pytest.approx(0.9, abs=0.001)

    async def test_recommendations_ordered_by_score_desc(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        games_scores = [(100, 0.6), (200, 0.9), (300, 0.75)]
        for appid, score in games_scores:
            game = make_game(db, steam_appid=appid)
            _make_recommendation(db, user, game, score=score)
        response = await client.get(f"/api/recommendations/{STEAM_ID}")
        scores = [r["score"] for r in response.json()]
        assert scores == sorted(scores, reverse=True)

    async def test_limit_parameter_respected(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        for i in range(10):
            game = make_game(db, steam_appid=1000 + i)
            _make_recommendation(db, user, game, score=round(0.5 + i * 0.04, 4))
        response = await client.get(f"/api/recommendations/{STEAM_ID}?limit=5")
        assert response.status_code == 200
        assert len(response.json()) <= 5


@pytest.mark.asyncio
class TestDiscoverRecommendations:
    async def test_discover_returns_404_for_unknown_user(self, client: AsyncClient):
        response = await client.get("/api/recommendations/99999999/discover")
        assert response.status_code == 404

    async def test_discover_returns_200_and_list(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=100, name="Catalog Game", genres=["Action"], igdb_rating=80.0)
        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[
            {"game_id": catalog.id, "steam_appid": None, "name": catalog.name, "header_image": None, "score": 0.85, "als_score": 0.0, "content_score": 0.85}
        ]):
            response = await client.get(f"/api/recommendations/{STEAM_ID}/discover?limit=10")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        if data:
            assert "game_id" in data[0] and "score" in data[0]
            assert data[0].get("steam_appid") is None


@pytest.mark.asyncio
class TestWishlist:
    async def test_wishlist_empty_by_default(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/recommendations/{STEAM_ID}/discover/wishlist")
        assert response.status_code == 200
        assert response.json() == []

    async def test_add_and_remove_from_wishlist(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=100, name="Wishlist Game")
        response_add = await client.post(f"/api/recommendations/{STEAM_ID}/discover/wishlist/{game.id}")
        assert response_add.status_code == 200
        assert response_add.json()["status"] in ("added", "already_in_wishlist")
        response_list = await client.get(f"/api/recommendations/{STEAM_ID}/discover/wishlist")
        assert response_list.status_code == 200
        assert len(response_list.json()) == 1
        assert response_list.json()[0]["game_id"] == game.id
        response_remove = await client.delete(f"/api/recommendations/{STEAM_ID}/discover/wishlist/{game.id}")
        assert response_remove.status_code == 200
        assert (await client.get(f"/api/recommendations/{STEAM_ID}/discover/wishlist")).json() == []

    async def test_add_to_wishlist_404_for_unknown_game(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.post(f"/api/recommendations/{STEAM_ID}/discover/wishlist/99999")
        assert response.status_code == 404


@pytest.mark.asyncio
class TestRefreshRecommendations:
    async def test_refresh_returns_202(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        with patch("api.recommendations._refresh_bg"):
            response = await client.post(f"/api/recommendations/{STEAM_ID}/refresh")
        assert response.status_code in (200, 202)

    async def test_refresh_status_returns_running_or_idle(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/recommendations/{STEAM_ID}/refresh-status")
        assert response.status_code == 200
        assert "running" in response.json()


@pytest.mark.asyncio
class TestExplanation:
    async def test_returns_cached_explanation_when_available(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        rec = _make_recommendation(db, user, game)
        # Set a cached explanation
        from models import Recommendation
        db.query(Recommendation).filter(Recommendation.id == rec.id).update(
            {"explanation_text": "You'd love this game because of its depth."}
        )
        db.commit()

        response = await client.get(f"/api/recommendations/{STEAM_ID}/570/explanation")
        assert response.status_code == 200
        data = response.json()
        assert "explanation" in data
        assert data["explanation"] == "You'd love this game because of its depth."

    async def test_returns_404_when_game_not_in_recs(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.get(f"/api/recommendations/{STEAM_ID}/99999/explanation")
        assert response.status_code == 404

    async def test_returns_404_when_user_not_found(self, client: AsyncClient):
        response = await client.get("/api/recommendations/99999999/570/explanation")
        assert response.status_code == 404

    async def test_refresh_flag_clears_cached_explanation(self, client: AsyncClient, db):
        from models import Recommendation
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570)
        rec = _make_recommendation(db, user, game)
        db.query(Recommendation).filter(Recommendation.id == rec.id).update(
            {"explanation_text": "Old stale explanation."}
        )
        db.commit()

        with patch("llm.ollama_client.generate_explanation", return_value="Fresh explanation."):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(
                    f"/api/recommendations/{STEAM_ID}/570/explanation?refresh=1"
                )
        assert response.status_code == 200
        assert response.json()["explanation"] != "Old stale explanation."

    async def test_generates_explanation_when_none_cached(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570, name="Dota 2")
        played_game = make_game(db, steam_appid=571, name="HL2")
        make_user_game(db, user, played_game, playtime_minutes=600)
        _make_recommendation(db, user, game)

        with patch("llm.ollama_client.generate_explanation", return_value="AI explanation here."):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(f"/api/recommendations/{STEAM_ID}/570/explanation")
        assert response.status_code == 200
        assert "explanation" in response.json()

    async def test_explanation_fallback_on_llm_error(self, client: AsyncClient, db):
        user = make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570, name="Dota 2")
        _make_recommendation(db, user, game)

        with patch("llm.ollama_client.generate_explanation", side_effect=RuntimeError("LLM down")):
            with patch("services.rag.retrieve_relevant_reviews", side_effect=RuntimeError("RAG down")):
                response = await client.get(f"/api/recommendations/{STEAM_ID}/570/explanation")
        assert response.status_code == 200
        data = response.json()
        assert "explanation" in data
        assert "Dota 2" in data["explanation"]


@pytest.mark.asyncio
class TestRefreshAlreadyRunning:
    async def test_returns_already_running_when_in_progress(self, client: AsyncClient, db):
        import api.recommendations as recs_module
        make_user(db, steam_id=STEAM_ID)

        recs_module._refreshing.add(STEAM_ID)
        try:
            response = await client.post(f"/api/recommendations/{STEAM_ID}/refresh")
            assert response.status_code == 200
            assert response.json()["status"] == "already_running"
        finally:
            recs_module._refreshing.discard(STEAM_ID)


class TestRefreshBackground:
    def test_refresh_bg_no_user_exits_gracefully(self, db):
        from api.recommendations import _refresh_bg
        _refresh_bg("99999999")

    def test_refresh_bg_with_user_no_recs(self, db):
        from api.recommendations import _refresh_bg
        make_user(db, steam_id=STEAM_ID)

        with (
            patch("recommender.hybrid.retrain_models"),
            patch("recommender.hybrid.generate_recommendations", return_value=[]),
        ):
            _refresh_bg(STEAM_ID)

    def test_refresh_bg_saves_recs_when_generated(self, db):
        from api.recommendations import _refresh_bg
        make_user(db, steam_id=STEAM_ID)
        game = make_game(db, steam_appid=570, name="Dota 2")

        recs = [{
            "steam_appid": 570,
            "name": "Dota 2",
            "header_image": None,
            "score": 0.9,
            "als_score": 0.0,
            "content_score": 0.9,
        }]

        with (
            patch("recommender.hybrid.retrain_models"),
            patch("recommender.hybrid.generate_recommendations", return_value=recs),
            patch("recommender.hybrid.save_recommendations"),
        ):
            _refresh_bg(STEAM_ID)
