"""
Integration tests for /api/llm/* endpoints.

Tests cover:
- POST /{steam_id}/chat  — gaming chat with and without library context
- POST /{steam_id}/mood  — mood-based game search with and without profile
"""
import pytest
from unittest.mock import patch
from httpx import AsyncClient

from tests.conftest import UNKNOWN_STEAM_ID, as_platform_user, make_user, make_game, make_user_game


STEAM_ID = "76561198000000001"


@pytest.mark.asyncio
class TestGamingChat:
    async def test_chat_with_unknown_user_still_works(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        with patch("api.llm_router.chat", return_value="Here are some recommendations!"):
            response = await client.post(
                f"/api/llm/chat",
                json={"message": "What game should I play?"},
            )
        assert response.status_code == 200
        assert "response" in response.json()

    async def test_chat_with_known_user_includes_top_games(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        make_user_game(db, user, game, playtime_minutes=600)

        with patch("api.llm_router.chat", return_value="Based on your library...") as mock_chat:
            response = await client.post(
                f"/api/llm/chat",
                json={"message": "What game should I play?"},
            )
        assert response.status_code == 200
        assert "response" in response.json()
        mock_chat.assert_called_once()

    async def test_chat_with_specific_context_game_ids(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")

        with patch("api.llm_router.chat", return_value="Based on selected games..."):
            response = await client.post(
                f"/api/llm/chat",
                json={"message": "Tell me about these games", "context_game_ids": [game.id]},
            )
        assert response.status_code == 200


@pytest.mark.asyncio
class TestMoodSearch:
    async def test_mood_search_with_unknown_user(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        from schemas import MoodSearchRead

        with patch("api.llm_router.build_mood_search_results", return_value=MoodSearchRead(query="x", matches=[], note="Not enough library or catalog data yet to search by mood.")):
            response = await client.post(
                f"/api/llm/mood",
                json={"message": "I want something relaxing"},
            )
        assert response.status_code == 200
        assert response.json()["matches"] == []
        assert response.json()["note"]

    async def test_mood_search_with_known_user_builds_profile(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        backlog_game = make_game(db, steam_appid=571, name="Stardew Valley")
        make_user_game(db, user, game, playtime_minutes=600, is_favorite=True)
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        from schemas import MoodSearchRead

        with patch("api.llm_router.build_mood_search_results", return_value=MoodSearchRead(query="x", matches=[])) as mock_build:
            response = await client.post(
                f"/api/llm/mood",
                json={"message": "I want something competitive"},
            )
        assert response.status_code == 200
        mock_build.assert_called_once()

    async def test_chat_and_mood_work_for_an_account_with_no_linked_steam_profile(self, client: AsyncClient):
        """The route only needs user.id — depending on current_steam_id was
        dead code that also 400'd any Xbox/PlayStation-only account."""
        from schemas import MoodSearchRead

        xbox_headers = as_platform_user("xbox-user-1", platform="xbox")
        with patch("api.llm_router.chat", return_value="Try something new!"):
            chat_response = await client.post("/api/llm/chat", json={"message": "hi"}, headers=xbox_headers)
        assert chat_response.status_code == 200

        with patch("api.llm_router.build_mood_search_results", return_value=MoodSearchRead(query="x", matches=[])):
            mood_response = await client.post("/api/llm/mood", json={"message": "something relaxing"}, headers=xbox_headers)
        assert mood_response.status_code == 200

    async def test_mood_search_rejects_an_overlong_message(self, client: AsyncClient):
        response = await client.post("/api/llm/mood", json={"message": "a" * 501})
        assert response.status_code == 422

    async def test_mood_search_returns_503_when_ollama_is_busy(self, client: AsyncClient):
        from services.rate_limiter import RateLimitTimeout

        with patch("api.llm_router.acquire", side_effect=RateLimitTimeout("no token")):
            response = await client.post("/api/llm/mood", json={"message": "something relaxing"})
        assert response.status_code == 503

    async def test_a_played_favorited_game_never_appears_in_the_live_response(self, client: AsyncClient, db):
        """End-to-end regression test for the live-confirmed bug (a 90+
        hour favorite recommended back as a fresh "cozy" discovery):
        drives the real route -> real service -> real (patched-at-the-ML-
        boundary) ranking, and asserts the played game's id is absent from
        the response — structural, not a string match on generated text."""
        from unittest.mock import MagicMock

        user = make_user(db)
        played_favorite = make_game(db, steam_appid=570, name="Hades II")
        make_user_game(db, user, played_favorite, playtime_minutes=5400, is_favorite=True, status="playing")
        backlog_game = make_game(db, steam_appid=571, name="Stardew Valley")
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        fake_vec = __import__("numpy").array([1.0, 0.0], dtype="float32")
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | A relaxing farming sim."}}

        with (
            patch("services.mood_search.embed_text", return_value=fake_vec),
            patch("services.mood_search.candidate_embedding_for", return_value=fake_vec),
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            response = await client.post("/api/llm/mood", json={"message": "something cozy and relaxing"})

        assert response.status_code == 200
        data = response.json()
        returned_ids = {m["game_id"] for m in data["matches"]}
        assert played_favorite.id not in returned_ids
        assert backlog_game.id in returned_ids
