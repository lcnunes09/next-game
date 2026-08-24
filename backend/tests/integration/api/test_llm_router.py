"""
Integration tests for /api/llm/* endpoints.

Tests cover:
- POST /{steam_id}/chat  — gaming chat with and without library context
- POST /{steam_id}/mood  — mood-based game search with and without profile
"""
import pytest
from unittest.mock import patch
from httpx import AsyncClient

from tests.conftest import UNKNOWN_STEAM_ID, make_user, make_game, make_user_game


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
        with patch("api.llm_router.mood_search", return_value="Try Celeste!"):
            response = await client.post(
                f"/api/llm/mood",
                json={"message": "I want something relaxing"},
            )
        assert response.status_code == 200
        assert "response" in response.json()

    async def test_mood_search_with_known_user_builds_profile(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        backlog_game = make_game(db, steam_appid=571, name="Stardew Valley")
        make_user_game(db, user, game, playtime_minutes=600, is_favorite=True)
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        with patch("api.llm_router.mood_search", return_value="Based on your taste...") as mock_mood:
            response = await client.post(
                f"/api/llm/mood",
                json={"message": "I want something competitive"},
            )
        assert response.status_code == 200
        mock_mood.assert_called_once()
