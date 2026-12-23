"""
Integration tests for /api/llm/* endpoints.

Tests cover:
- POST /{steam_id}/chat  — gaming chat with and without library context
- POST /{steam_id}/mood  — mood-based game search with and without profile
"""
import pytest
from unittest.mock import patch
from httpx import AsyncClient

from tests.conftest import (
    UNKNOWN_STEAM_ID,
    as_platform_user,
    make_user,
    make_game,
    make_user_game,
    make_user_game_source,
)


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

    async def test_history_is_forwarded_in_order(self, client: AsyncClient, db):
        make_user(db)
        history = [
            {"role": "user", "content": "What's my most played game?"},
            {"role": "assistant", "content": "Dota 2."},
        ]
        with patch("api.llm_router.chat", return_value="ok") as mock_chat:
            response = await client.post(
                "/api/llm/chat", json={"message": "Have I finished it?", "history": history},
            )
        assert response.status_code == 200
        assert mock_chat.call_args.kwargs["history"] == history

    async def test_history_is_capped_by_the_schema(self, client: AsyncClient, db):
        make_user(db)
        history = [{"role": "user", "content": f"q{i}"} for i in range(11)]
        response = await client.post("/api/llm/chat", json={"message": "hi", "history": history})
        assert response.status_code == 422


def _fabricating_ollama(reply: str):
    """An Ollama client that answers with a fabricated reply, so a test can
    show both what the endpoint actually sent and what survived validation."""
    from unittest.mock import MagicMock

    client = MagicMock()
    client.chat.return_value = {"message": {"content": reply}}
    return client


def _seed_library(db, user):
    from datetime import datetime

    rpg, adv = ["Role-playing (RPG)"], ["Adventure"]
    # No status count is 2, so the fabricated "two RPGs" below has nothing
    # in the sheet to hide behind.
    games = [
        ("Assassin's Creed Shadows", 13542, "playing", 10, datetime(2026, 9, 6), rpg),
        ("Ghost of Tsushima", 12168, "played", None, datetime(2026, 2, 25), adv),
        ("DRAGON QUEST III HD-2D Remake", 7287, "played", 10, None, rpg),
        ("NieR:Automata", 5615, "played", 10, None, rpg),
        ("Hades II", 5456, "played", 10, None, adv),
        ("Windbound", 60, "abandoned", 9, None, adv),
        ("ELDEN RING", 330, "paused", None, None, rpg),
        ("Crime Scene Cleaner", 920, "played", None, datetime(2026, 9, 7), adv),
        ("The Forgotten City", 0, "backlog", None, None, adv),
        ("Disco Elysium", 0, "backlog", None, None, rpg),
        ("Persona 5 Royal", 0, "backlog", None, None, rpg),
        ("Baldur's Gate 3", 0, "backlog", None, None, rpg),
    ]
    for i, (name, minutes, status, rating, last_played, genres) in enumerate(games):
        game = make_game(db, steam_appid=5000 + i, name=name, genres=genres)
        make_user_game(
            db, user, game, playtime_minutes=minutes, status=status,
            personal_rating=rating, last_played=last_played,
        )


@pytest.mark.asyncio
class TestGroundedChatRegression:
    """Each case pairs a real data question with the fabricated answer the
    ungrounded chat used to give it, and checks two things: the true fact
    reached the model, and the fabrication did not reach the user."""

    async def _ask(self, client, message, reply):
        ollama = _fabricating_ollama(reply)
        with patch("llm.ollama_client._get_client", return_value=ollama), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            response = await client.post("/api/llm/chat", json={"message": message})
        assert response.status_code == 200
        sent = ollama.chat.call_args.kwargs["messages"][-1]["content"]
        return sent, response.json()["response"]

    async def test_games_owned(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, answer = await self._ask(
            client, "How many games do I own in my library, and what should I play next?",
            "Based on the list provided, you have 10 games in your library. You own 12 games.",
        )
        assert "Games owned: 12" in sent
        assert "10 games" not in answer
        assert "You own 12 games." in answer

    async def test_most_played_hours(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, answer = await self._ask(
            client, "What is my most played game and how many hours do I have in it?",
            "Your most played game is Assassin's Creed Shadows with over 50 hours. "
            "Assassin's Creed Shadows has 225.7 hours.",
        )
        assert "- Assassin's Creed Shadows: 225.7h (playing)" in sent
        assert "over 50 hours" not in answer
        assert "225.7 hours" in answer

    async def test_total_hours(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, answer = await self._ask(
            client, "How many hours have I played in total, and what should I play next?",
            "You have likely accumulated approximately 200-250 hours of gameplay.",
        )
        assert "Total hours played: 756.3h" in sent
        assert "200-250" not in answer

    async def test_backlog_count(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, answer = await self._ask(
            client, "How many games are in my backlog, and what should I play next?",
            "You have a total of 9 games in your backlog.",
        )
        assert "backlog 4" in sent
        assert "9 games" not in answer

    async def test_recently_played(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, _ = await self._ask(client, "Which games did I play most recently?", "Probably NieR.")
        recent = sent.split("Most recently played, most recent first:")[1]
        assert recent.index("Crime Scene Cleaner") < recent.index("Assassin's Creed Shadows")
        assert "last played 2026-09-07" in recent

    async def test_highest_rated(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, answer = await self._ask(
            client, "What is my highest rated game, and what should I play next?",
            "Your highest rated game is Ghost of Tsushima with a rating of 9.5/10. "
            "DRAGON QUEST III HD-2D Remake is rated 10/10.",
        )
        assert "- DRAGON QUEST III HD-2D Remake: 10/10 (played)" in sent
        assert "9.5/10" not in answer
        assert "10/10" in answer

    async def test_general_question_is_left_alone(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        _, answer = await self._ask(
            client, "What makes From Software games special?",
            "Their 3 Souls games share deliberate combat.",
        )
        assert answer == "Their 3 Souls games share deliberate combat."

    async def test_owned_title_lookup(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, answer = await self._ask(
            client, "Do I own Elden Ring? Have I played it?",
            "You own ELDEN RING; it is paused at 5.5h. It has 300 hours in it.",
        )
        assert "- ELDEN RING — owned: yes; status: paused; played: 5.5h" in sent
        assert "paused at 5.5h" in answer
        assert "300 hours" not in answer

    async def test_unowned_title_gets_a_not_found_line(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        line = "No game matching 'Bloodborne' found in your library or wishlist."
        sent, answer = await self._ask(
            client, "Do I own Bloodborne?",
            "You own Bloodborne and have played it for 40 hours.",
        )
        assert line in sent
        assert answer == line

    async def test_follow_up_pronoun_points_at_the_previous_turns_game(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        ollama = _fabricating_ollama("Yes, you have finished DRAGON QUEST III HD-2D Remake.")
        history = [
            {"role": "user", "content": "What's my most played game?"},
            {"role": "assistant", "content": "Your most played game is Assassin's Creed Shadows, with 225.7 hours."},
        ]
        with patch("llm.ollama_client._get_client", return_value=ollama), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            response = await client.post(
                "/api/llm/chat", json={"message": "Have I finished it, and is it good?", "history": history},
            )
        assert response.status_code == 200
        sent = ollama.chat.call_args.kwargs["messages"][-1]["content"]
        assert "- Assassin's Creed Shadows — owned: yes; status: playing; played: 225.7h" in sent
        # The status word "finished" must not hand the model a list of every
        # played game to answer about instead.
        assert "with status played" not in sent

    async def test_rpgs_in_backlog(self, client: AsyncClient, db):
        _seed_library(db, make_user(db))
        sent, answer = await self._ask(
            client, "How many RPGs do I have in my backlog?",
            "You have two RPGs in your backlog. You have 3 RPGs in your backlog.",
        )
        assert "Games matching 'rpgs' with status backlog: 3 (examples, not all):" in sent
        assert "- Disco Elysium (backlog, 0.0h)" in sent
        assert "two RPGs" not in answer
        assert "You have 3 RPGs in your backlog." in answer

    async def test_recently_played_on_a_named_platform(self, client: AsyncClient, db):
        from datetime import datetime

        user = make_user(db)
        on_ps = make_game(db, steam_appid=201, name="Ghost of Tsushima")
        ug_ps_old = make_user_game(
            db, user, on_ps, status="played", playtime_minutes=6000, last_played=datetime(2025, 1, 1),
        )
        make_user_game_source(db, ug_ps_old, "playstation")
        recent_ps = make_game(db, steam_appid=202, name="Astro Bot")
        ug_ps_recent = make_user_game(
            db, user, recent_ps, status="playing", playtime_minutes=120, last_played=datetime(2026, 9, 1),
        )
        make_user_game_source(db, ug_ps_recent, "playstation")
        on_xbox = make_game(db, steam_appid=203, name="Forza")
        ug_xbox = make_user_game(
            db, user, on_xbox, status="playing", playtime_minutes=900, last_played=datetime(2026, 9, 5),
        )
        make_user_game_source(db, ug_xbox, "xbox")

        sent, answer = await self._ask(
            client, "What did I play recently on PlayStation?",
            "You recently played Astro Bot on PlayStation for 50 hours. You played Astro Bot for 2.0 hours.",
        )
        assert "Games on PlayStation you own: 2 (examples, not all):" in sent
        block = sent.split("Games on PlayStation you own:")[1]
        assert "- Astro Bot (playing, 2.0h, last played 2026-09-01)" in block
        # Forza is Xbox-only — it may legitimately still appear in the
        # always-on "most played"/"recent" lists elsewhere in the prompt,
        # but never in the PlayStation-filtered block itself.
        assert "Forza" not in block
        assert "50 hours" not in answer
        assert "2.0 hours" in answer

    async def test_a_real_game_from_the_general_sheet_is_not_misattributed_to_the_wrong_platform(
        self, client: AsyncClient, db,
    ):
        # A real game with genuinely correct hours, but on the wrong
        # platform — the number check alone can't catch this, since the
        # number really is one the sheet stated.
        from datetime import datetime

        user = make_user(db)
        on_ps = make_game(db, steam_appid=211, name="Ghost of Tsushima")
        ug_ps = make_user_game(
            db, user, on_ps, status="played", playtime_minutes=6000, last_played=datetime(2025, 1, 1),
        )
        make_user_game_source(db, ug_ps, "playstation")
        on_xbox = make_game(db, steam_appid=212, name="Forza")
        ug_xbox = make_user_game(
            db, user, on_xbox, status="playing", playtime_minutes=900, last_played=datetime(2026, 9, 5),
        )
        make_user_game_source(db, ug_xbox, "xbox")

        sent, answer = await self._ask(
            client, "What did I play recently on PlayStation?",
            "You recently played Forza on PlayStation for 15.0 hours.",
        )
        # Forza is real and its hours are real — it genuinely is the most
        # recently played game overall, just not on PlayStation.
        assert "- Forza: last played 2026-09-05, 15.0h total (playing)" in sent
        assert "Games on PlayStation you own: 1 (examples, not all):" in sent
        assert "- Ghost of Tsushima (played, 100.0h, last played 2025-01-01)" in sent
        # The model's own answer is fully discarded (it named the wrong-
        # platform game), so the fallback is the real filtered list itself,
        # not a generic apology.
        assert answer == "Games on PlayStation you own (1 total): Ghost of Tsushima (last played 2025-01-01)."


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

    async def test_a_played_favorited_game_is_excluded_from_the_endpoint_response(self, client: AsyncClient, db):
        """End-to-end: drives the real route -> real service -> real
        (patched-at-the-ML-boundary) ranking, and asserts a played,
        favorited game's id is absent from the response — structural, not
        a string match on generated text."""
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


@pytest.mark.asyncio
class TestWarmAndStatus:
    """specs/model-lifecycle.md Phase 2: the UI asks the LLM to get ready when
    the user is about to use it, and can see whether it is in memory."""

    async def test_warm_returns_202_and_schedules_the_load(self, client: AsyncClient):
        with patch("api.llm_router.warm_model", return_value=True) as warm:
            response = await client.post("/api/llm/warm")
        assert response.status_code == 202
        assert response.json() == {"status": "warming"}
        # Background tasks run after the response is sent; the test client
        # waits for them, so the call is visible here.
        warm.assert_called_once_with()

    async def test_warm_requires_the_api_key(self):
        from httpx import ASGITransport
        from main import app

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as unauth:
            with patch("api.llm_router.warm_model") as warm:
                response = await unauth.post("/api/llm/warm")
        assert response.status_code == 401
        warm.assert_not_called()

    async def test_status_reports_model_state(self, client: AsyncClient):
        state = {"state": "unloaded", "model": "openhermes", "expires_at": None}
        with patch("api.llm_router.model_status", return_value=state):
            response = await client.get("/api/llm/status")
        assert response.status_code == 200
        assert response.json() == state


@pytest.mark.asyncio
async def test_health_does_not_depend_on_ollama(client: AsyncClient):
    """/health means "this process accepts requests". The LLM is unloaded most
    of the time by design, so its state must never make the backend unhealthy."""
    with patch("llm.ollama_client._get_client", side_effect=ConnectionError("down")):
        response = await client.get("/health")
    assert response.status_code == 200


# ── AI turned off (specs/model-lifecycle.md, Phase 4) ────────────────────────


@pytest.fixture
def ai_off(monkeypatch):
    """The one switch `next-game ai off` flips (AI_ENABLED=false)."""
    from config import get_settings
    monkeypatch.setattr(get_settings(), "ai_enabled", False)


@pytest.mark.asyncio
class TestAiTurnedOff:
    async def test_chat_says_ai_is_off_and_never_calls_the_model(self, client: AsyncClient, ai_off):
        with patch("api.llm_router.chat") as mock_chat:
            response = await client.post("/api/llm/chat", json={"message": "hi"})
        assert response.status_code == 503
        assert response.json()["detail"] == {"code": "ai_off", "message": "AI is turned off."}
        mock_chat.assert_not_called()

    async def test_mood_says_ai_is_off_and_never_searches(self, client: AsyncClient, ai_off):
        with patch("api.llm_router.build_mood_search_results") as mock_mood:
            response = await client.post("/api/llm/mood", json={"message": "cozy"})
        assert response.status_code == 503
        assert response.json()["detail"] == "AI is turned off."
        mock_mood.assert_not_called()

    async def test_warm_does_nothing_and_reports_disabled(self, client: AsyncClient, ai_off):
        with patch("api.llm_router.warm_model") as mock_warm:
            response = await client.post("/api/llm/warm")
        assert response.status_code == 202
        assert response.json() == {"status": "disabled"}
        mock_warm.assert_not_called()

    async def test_status_reports_disabled_without_asking_ollama(self, client: AsyncClient, ai_off):
        with patch("llm.ollama_client._get_client") as mock_client:
            response = await client.get("/api/llm/status")
        assert response.status_code == 200
        assert response.json()["state"] == "disabled"
        mock_client.assert_not_called()

    async def test_health_is_unaffected(self, client: AsyncClient, ai_off):
        response = await client.get("/health")
        assert response.status_code == 200

    async def test_review_improve_says_ai_is_off(self, client: AsyncClient, ai_off):
        with patch("api.reviews.improve_review_text") as mock_improve:
            response = await client.post(
                "/api/reviews/improve", json={"review_text": "this game is grate"},
            )
        assert response.status_code == 503
        assert response.json()["detail"] == "AI is turned off."
        mock_improve.assert_not_called()

    async def test_model_status_reports_disabled_without_asking_ollama(self, client: AsyncClient, ai_off):
        response = await client.get("/api/dataset/model-status")
        assert response.status_code == 200
        assert response.json()["status"] == "disabled"

    async def test_turning_it_back_on_restores_chat(self, client: AsyncClient, monkeypatch):
        from config import get_settings
        monkeypatch.setattr(get_settings(), "ai_enabled", False)
        assert (await client.post("/api/llm/chat", json={"message": "hi"})).status_code == 503
        monkeypatch.setattr(get_settings(), "ai_enabled", True)
        with patch("api.llm_router.chat", return_value="back"):
            response = await client.post("/api/llm/chat", json={"message": "hi"})
        assert response.status_code == 200
        assert response.json()["response"] == "back"


@pytest.mark.asyncio
class TestChatFailureStatuses:
    async def test_ai_switched_off_mid_request_is_the_off_message(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.llm_router.chat", side_effect=__import__("llm.ollama_client", fromlist=["AiDisabled"]).AiDisabled("off")):
            response = await client.post("/api/llm/chat", json={"message": "hi"})
        assert response.status_code == 503
        assert response.json()["detail"] == {"code": "ai_off", "message": "AI is turned off."}

    async def test_every_chat_failure_carries_a_short_code(self, client: AsyncClient, db):
        from llm.ollama_client import ChatModelError

        make_user(db)
        for error, status, code in [(ChatModelError("unreachable"), 503, "unreachable"), (ChatModelError("timeout"), 504, "timeout")]:
            with patch("api.llm_router.chat", side_effect=error):
                response = await client.post("/api/llm/chat", json={"message": "hi"})
            assert response.status_code == status
            assert response.json()["detail"]["code"] == code
            assert response.json()["detail"]["message"]

    async def test_a_busy_model_is_coded_busy(self, client: AsyncClient, db):
        from services.rate_limiter import RateLimitTimeout

        make_user(db)
        with patch("api.llm_router.acquire", side_effect=RateLimitTimeout("x")):
            response = await client.post("/api/llm/chat", json={"message": "hi"})
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "busy"


class _FakeRequest:
    """Only what the router asks a request: is the browser still there?"""

    def __init__(self, gone_after: float | None):
        import time
        self._gone_at = None if gone_after is None else time.monotonic() + gone_after

    async def is_disconnected(self) -> bool:
        import time
        return self._gone_at is not None and time.monotonic() >= self._gone_at


@pytest.mark.asyncio
class TestCancellableChat:
    async def test_a_browser_that_leaves_cancels_the_model_call(self):
        import threading

        from api.llm_router import run_cancellable
        from llm.ollama_client import ChatCancelled

        seen = {}

        def work(call):
            seen["call"] = call
            threading.Event().wait(timeout=5) if not call.cancelled else None
            for _ in range(50):  # the model call ends once the call is cancelled
                if call.cancelled:
                    raise ChatCancelled()
                threading.Event().wait(0.05)
            return "late"

        result = await run_cancellable(_FakeRequest(gone_after=0.1), work, poll_seconds=0.05)

        assert result is None
        assert seen["call"].cancelled

    async def test_a_browser_that_stays_gets_the_answer(self):
        from api.llm_router import run_cancellable

        assert await run_cancellable(_FakeRequest(gone_after=None), lambda call: "answer", poll_seconds=0.05) == "answer"

    async def test_a_timeout_starts_loading_the_model_again(self, client: AsyncClient, db):
        from llm.ollama_client import ChatModelError

        make_user(db)
        with patch("api.llm_router.chat", side_effect=ChatModelError("timeout")), \
             patch("api.llm_router.warm_model") as warm:
            response = await client.post("/api/llm/chat", json={"message": "hi"})
            import time
            for _ in range(40):
                if warm.called:
                    break
                time.sleep(0.05)
        assert response.status_code == 504
        warm.assert_called_once()

    async def test_an_outage_does_not_start_loading(self, client: AsyncClient, db):
        from llm.ollama_client import ChatModelError

        make_user(db)
        with patch("api.llm_router.chat", side_effect=ChatModelError("unreachable")), \
             patch("api.llm_router.warm_model") as warm:
            await client.post("/api/llm/chat", json={"message": "hi"})
        warm.assert_not_called()
