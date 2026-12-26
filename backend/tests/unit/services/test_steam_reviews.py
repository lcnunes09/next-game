"""
Unit tests for services/steam_reviews.py

Tests cover:
- build_training_pair: output structure, genre/theme/mode/developer inclusion,
  sentiment string, playtime formatting
- fetch_reviews: HTTP call structure, rate-limit error, short review filtering,
  text truncation (mocked HTTP client)
"""
import json

import pytest
import respx
import httpx
from unittest.mock import AsyncMock, patch

from services import steam_reviews
from services.rate_limiter import Lane
from services.steam_reviews import build_training_pair, SteamRateLimitError, SteamReviewsError, fetch_reviews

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

URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"


def _wrap(reviews, cursor="next-page-token", num=None):
    """The new endpoint nests everything under a top-level "response" key."""
    body = {
        "query_summary": {"num_reviews": len(reviews) if num is None else num},
        "reviews": reviews,
    }
    if cursor is not None:
        body["cursor"] = cursor
    return {"response": body}


def _review(rid="111", text=None, voted_up=True, votes_up=100, minutes=3600):
    return {
        "recommendationid": rid,
        "review": text if text is not None else "A" * 120,
        "voted_up": voted_up,
        "votes_up": votes_up,
        "author": {"playtime_forever": minutes},
    }


def _serve(url, first, *, extra=()):
    """First page, then an empty page (how Steam ends a listing)."""
    return respx.get(url).mock(side_effect=[first, *extra, httpx.Response(200, json=_wrap([]))])


REVIEWS_RESPONSE = _wrap([_review("111"), _review("222", text="Short")])


@pytest.mark.asyncio
class TestFetchReviews:
    async def test_fetches_reviews_successfully(self):
        with respx.mock:
            _serve(URL, httpx.Response(200, json=REVIEWS_RESPONSE))
            results = await fetch_reviews(570, num=10)
        assert len(results) == 1  # the short one is filtered out
        assert results[0]["review_id"] == "111"
        assert results[0]["voted_up"] is True
        assert results[0]["votes_helpful"] == 100  # stored from votes_up
        assert results[0]["author_playtime_hours"] == 60.0

    async def test_sends_appid_and_options_in_input_json(self):
        with respx.mock:
            route = _serve(URL, httpx.Response(200, json=REVIEWS_RESPONSE))
            await fetch_reviews(570, num=10)
        sent = json.loads(route.calls[0].request.url.params["input_json"])
        assert sent["appid"] == 570
        assert sent["languages"] == ["english"]
        assert sent["cursor"] == "*"
        assert sent["num_per_page"] == 10

    async def test_missing_vote_field_defaults_to_zero(self):
        review = _review()
        del review["votes_up"]
        with respx.mock:
            _serve(URL, httpx.Response(200, json=_wrap([review])))
            results = await fetch_reviews(570)
        assert results[0]["votes_helpful"] == 0

    async def test_follows_the_cursor_to_the_next_page(self):
        pages = [
            httpx.Response(200, json=_wrap([_review("1")], cursor="next")),
            httpx.Response(200, json=_wrap([_review("2")], cursor="next2")),
            httpx.Response(200, json=_wrap([])),
        ]
        with respx.mock:
            route = respx.get(URL).mock(side_effect=pages)
            results = await fetch_reviews(570, num=5)
        assert [r["review_id"] for r in results] == ["1", "2"]
        second = json.loads(route.calls[1].request.url.params["input_json"])
        assert second["cursor"] == "next"

    async def test_reads_the_cursor_inside_response_after_the_reviews(self):
        """Real shape: {"response": {"query_summary":..., "reviews": [...], "cursor": ..., "day_range_used": ..., "total_matching": ...}}"""
        body = {"response": {
            "query_summary": {"num_reviews": 1},
            "reviews": [_review("1")],
            "cursor": "made-up-token==",
            "day_range_used": 30,
            "total_matching": 845,
        }}
        with respx.mock:
            route = _serve(URL, httpx.Response(200, json=body))
            await fetch_reviews(570, num=5)
        second = json.loads(route.calls[1].request.url.params["input_json"])
        assert second["cursor"] == "made-up-token=="

    async def test_a_non_empty_page_without_a_cursor_raises_not_empty(self):
        body = {"response": {"query_summary": {"num_reviews": 1}, "reviews": [_review("1", text="Short")]}}
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, json=body))
            with pytest.raises(SteamReviewsError):
                await fetch_reviews(570)

    async def test_a_repeated_cursor_raises_instead_of_looping(self):
        page = httpx.Response(200, json=_wrap([_review("1")], cursor="*"))
        with respx.mock:
            respx.get(URL).mock(return_value=page)
            with pytest.raises(SteamReviewsError):
                await fetch_reviews(570, num=5)

    async def test_short_reviews_filtered_out(self):
        with respx.mock:
            _serve(URL, httpx.Response(200, json=_wrap([_review(text="Too short")])))
            results = await fetch_reviews(999)
        assert results == []

    async def test_rate_limit_raises_exception(self):
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(429))
            with pytest.raises(SteamRateLimitError):
                await fetch_reviews(570)

    async def test_review_text_capped_at_3000_chars(self):
        with respx.mock:
            _serve(URL, httpx.Response(200, json=_wrap([_review(text="A" * 4000)])))
            results = await fetch_reviews(570)
        assert len(results[0]["review_text"]) == 3000

    async def test_playtime_converted_from_minutes(self):
        with respx.mock:
            _serve(URL, httpx.Response(200, json=_wrap([_review(minutes=120)])))
            results = await fetch_reviews(570)
        assert results[0]["author_playtime_hours"] == 2.0

    async def test_empty_reviews_response_returns_empty_list(self):
        with respx.mock:
            _serve(URL, httpx.Response(200, json=_wrap([])))
            results = await fetch_reviews(570)
        assert results == []

    async def test_a_game_with_no_reviews_key_is_a_genuine_empty_result(self):
        """Valve's JSON omits empty lists, so a missing key is "no reviews"."""
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, json={"response": {"query_summary": {"num_reviews": 0}}}))
            assert await fetch_reviews(570) == []


@pytest.mark.asyncio
class TestFailuresAreNotEmptyResults:
    """A failed call must raise, so callers never record it as "no reviews"
    (that is what marked games exhausted when the old endpoint was retired)."""

    @pytest.mark.parametrize("response", [
        httpx.Response(302, headers={"location": "https://store.steampowered.com/"}),
        httpx.Response(500),
        httpx.Response(403),
        httpx.Response(200, text="<html>not json</html>", headers={"content-type": "text/html"}),
        httpx.Response(200, json=["unexpected"]),
    ])
    async def test_raises_steam_reviews_error(self, response):
        with respx.mock:
            respx.get(URL).mock(return_value=response)
            with pytest.raises(SteamReviewsError):
                await fetch_reviews(570)

    async def test_a_network_error_raises_steam_reviews_error(self):
        with respx.mock:
            respx.get(URL).mock(side_effect=httpx.ConnectError("down"))
            with pytest.raises(SteamReviewsError):
                await fetch_reviews(570)

    async def test_a_failure_on_a_later_page_raises_instead_of_returning_partial(self):
        pages = [httpx.Response(200, json=_wrap([_review("1")], cursor="next")), httpx.Response(500)]
        with respx.mock:
            respx.get(URL).mock(side_effect=pages)
            with pytest.raises(SteamReviewsError):
                await fetch_reviews(570, num=5)


@pytest.mark.asyncio
class TestRateLimiting:
    """
    The reviews call shares the steam_store budget with storesearch/SteamSpy
    tag lookups, so it must not race an independent throttle.
    """

    async def test_acquires_the_steam_store_bucket_before_each_page(self, monkeypatch):
        acquire_mock = AsyncMock(return_value=None)
        monkeypatch.setattr(steam_reviews, "acquire_async", acquire_mock)
        with respx.mock:
            _serve(URL, httpx.Response(200, json=REVIEWS_RESPONSE))
            await fetch_reviews(570, num=10, lane=Lane.INTERACTIVE)

        assert acquire_mock.await_count == 2  # one per page: the reviews, then the empty last page
        args, kwargs = acquire_mock.call_args
        assert args[1] == "steam_store"
        assert kwargs["lane"] is Lane.INTERACTIVE

    async def test_a_429_penalizes_the_steam_store_bucket(self, monkeypatch):
        calls = []
        monkeypatch.setattr(steam_reviews, "penalize", lambda *a, **k: calls.append((a, k)))
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(429))
            with pytest.raises(SteamRateLimitError):
                await fetch_reviews(570)

        assert len(calls) == 1
        args, kwargs = calls[0]
        assert args[1] == "steam_store"
