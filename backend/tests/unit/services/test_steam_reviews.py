"""
Unit tests for services/steam_reviews.py

Tests cover:
- build_training_pair: output structure, genre/theme/mode/developer inclusion,
  sentiment string, playtime formatting
- fetch_reviews: HTTP call structure, rate-limit error, short review filtering,
  text truncation (mocked HTTP client)
"""
import pytest
import respx
import httpx
from unittest.mock import AsyncMock, patch

from services import steam_reviews
from services.rate_limiter import Lane
from services.steam_reviews import build_training_pair, SteamRateLimitError, fetch_reviews

# The shared rate limiter's default is neutralized suite-wide by
# tests/conftest.py's `_no_real_rate_limit_wait` — TestRateLimiting below
# overrides that locally to observe the real acquire/penalize calls.


# ── build_training_pair ───────────────────────────────────────────────────────

class TestBuildTrainingPair:
    def _base_review(self, voted_up=True, hours=10.0):
        return {
            "review_id": "abc123",
            "review_text": "This is a great game with excellent mechanics.",
            "voted_up": voted_up,
            "votes_helpful": 50,
            "author_playtime_hours": hours,
        }

    def _base_meta(self):
        return {
            "genres": ["Action", "RPG"],
            "themes": ["Fantasy"],
            "game_modes": ["Single player"],
            "developer": "CD Projekt RED",
        }

    def test_returns_tuple_of_two_strings(self):
        result = build_training_pair("Game Name", self._base_meta(), self._base_review())
        assert isinstance(result, tuple)
        assert len(result) == 2
        training_input, training_output = result
        assert isinstance(training_input, str)
        assert isinstance(training_output, str)

    def test_output_is_original_review_text(self):
        review = self._base_review()
        _, output = build_training_pair("Game", self._base_meta(), review)
        assert output == review["review_text"]

    def test_input_contains_game_name(self):
        inp, _ = build_training_pair("The Witcher 3", self._base_meta(), self._base_review())
        assert "The Witcher 3" in inp

    def test_input_contains_genres(self):
        inp, _ = build_training_pair("Game", self._base_meta(), self._base_review())
        assert "Action" in inp
        assert "RPG" in inp

    def test_input_contains_developer(self):
        inp, _ = build_training_pair("Game", self._base_meta(), self._base_review())
        assert "CD Projekt RED" in inp

    def test_input_positive_sentiment_label(self):
        inp, _ = build_training_pair("Game", self._base_meta(), self._base_review(voted_up=True))
        assert "positive" in inp.lower()

    def test_input_negative_sentiment_label(self):
        inp, _ = build_training_pair("Game", self._base_meta(), self._base_review(voted_up=False))
        assert "negative" in inp.lower()

    def test_input_contains_playtime_hours(self):
        inp, _ = build_training_pair("Game", self._base_meta(), self._base_review(hours=42.0))
        assert "42" in inp

    def test_missing_themes_not_included_in_input(self):
        meta = {"genres": ["Action"], "themes": [], "game_modes": [], "developer": ""}
        inp, _ = build_training_pair("Game", meta, self._base_review())
        assert "Themes:" not in inp

    def test_missing_developer_not_included_in_input(self):
        meta = {"genres": ["Action"], "themes": [], "game_modes": [], "developer": ""}
        inp, _ = build_training_pair("Game", meta, self._base_review())
        assert "Developer:" not in inp

    def test_genres_capped_at_4(self):
        meta = {
            "genres": ["Action", "RPG", "Strategy", "Puzzle", "Horror", "Adventure"],
            "themes": [],
            "game_modes": [],
            "developer": "",
        }
        inp, _ = build_training_pair("Game", meta, self._base_review())
        # Only first 4 genres joined
        assert "Horror" not in inp
        assert "Adventure" not in inp


# ── fetch_reviews (mocked HTTP) ───────────────────────────────────────────────

REVIEWS_RESPONSE = {
    "success": 1,
    "reviews": [
        {
            "recommendationid": "111",
            "review": "This is a really great game with excellent mechanics, fun gameplay, deep lore, and a fantastic story.",
            "voted_up": True,
            "votes_helpful": 100,
            "author": {"playtime_forever": 3600},  # 60 hours
        },
        {
            "recommendationid": "222",
            "review": "Short",  # will be filtered (< 80 chars)
            "voted_up": False,
            "votes_helpful": 5,
            "author": {"playtime_forever": 60},
        },
    ],
    "query_summary": {"num_reviews": 2},
    "cursor": None,
}


@pytest.mark.asyncio
class TestFetchReviews:
    async def test_fetches_reviews_successfully(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/570").mock(
                return_value=httpx.Response(200, json=REVIEWS_RESPONSE)
            )
            results = await fetch_reviews(570, num=10)
        # Only long reviews should be included (short filtered out)
        assert len(results) == 1
        assert results[0]["review_id"] == "111"

    async def test_short_reviews_filtered_out(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/999").mock(
                return_value=httpx.Response(200, json={
                    "reviews": [
                        {"recommendationid": "x", "review": "Too short", "voted_up": True, "votes_helpful": 1, "author": {"playtime_forever": 0}},
                    ],
                    "query_summary": {"num_reviews": 1},
                    "cursor": None,
                })
            )
            results = await fetch_reviews(999)
        assert results == []

    async def test_rate_limit_raises_exception(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/570").mock(
                return_value=httpx.Response(429)
            )
            with pytest.raises(SteamRateLimitError):
                await fetch_reviews(570)

    async def test_review_text_capped_at_3000_chars(self):
        long_text = "A" * 4000
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/570").mock(
                return_value=httpx.Response(200, json={
                    "reviews": [
                        {"recommendationid": "z", "review": long_text, "voted_up": True, "votes_helpful": 10, "author": {"playtime_forever": 600}},
                    ],
                    "query_summary": {"num_reviews": 1},
                    "cursor": None,
                })
            )
            results = await fetch_reviews(570)
        assert len(results[0]["review_text"]) == 3000

    async def test_playtime_converted_from_minutes(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/570").mock(
                return_value=httpx.Response(200, json={
                    "reviews": [
                        {
                            "recommendationid": "p",
                            "review": "A" * 100,
                            "voted_up": True,
                            "votes_helpful": 1,
                            "author": {"playtime_forever": 120},  # 120 minutes = 2 hours
                        }
                    ],
                    "query_summary": {"num_reviews": 1},
                    "cursor": None,
                })
            )
            results = await fetch_reviews(570)
        assert results[0]["author_playtime_hours"] == 2.0

    async def test_empty_reviews_response_returns_empty_list(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/570").mock(
                return_value=httpx.Response(200, json={
                    "reviews": [],
                    "query_summary": {"num_reviews": 0},
                    "cursor": None,
                })
            )
            results = await fetch_reviews(570)
        assert results == []


@pytest.mark.asyncio
class TestRateLimiting:
    """
    store.steampowered.com serves both reviews and storesearch/SteamSpy tag
    lookups (via game_features.py) — they must share one budget, not race
    two independent throttles against the same real host.
    """

    async def test_acquires_the_steam_store_bucket_before_each_page(self, monkeypatch):
        acquire_mock = AsyncMock(return_value=None)
        monkeypatch.setattr(steam_reviews, "acquire_async", acquire_mock)
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/570").mock(
                return_value=httpx.Response(200, json=REVIEWS_RESPONSE)
            )
            await fetch_reviews(570, num=10, lane=Lane.INTERACTIVE)

        acquire_mock.assert_awaited_once()
        args, kwargs = acquire_mock.call_args
        assert args[1] == "steam_store"
        assert kwargs["lane"] is Lane.INTERACTIVE

    async def test_a_429_penalizes_the_steam_store_bucket(self, monkeypatch):
        calls = []
        monkeypatch.setattr(steam_reviews, "penalize", lambda *a, **k: calls.append((a, k)))
        with respx.mock:
            respx.get("https://store.steampowered.com/appreviews/570").mock(
                return_value=httpx.Response(429)
            )
            with pytest.raises(SteamRateLimitError):
                await fetch_reviews(570)

        assert len(calls) == 1
        args, kwargs = calls[0]
        assert args[1] == "steam_store"
