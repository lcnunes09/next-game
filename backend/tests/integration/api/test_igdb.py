"""
Integration tests for IGDB API client (api/igdb.py).

Tests:
- Token caching and refresh
- IGDB query execution
- Steam → IGDB ID lookup
- Game data fetching and parsing
- Enrichment endpoints
"""
import pytest
import respx
import httpx
from httpx import AsyncClient
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from models import Game


@pytest.mark.asyncio
class TestIGDBTokenManagement:
    async def test_get_igdb_token_fetches_new_token(self):
        from api.igdb import get_igdb_token, _token_cache, IGDB_TOKEN_URL
        
        # Clear cache
        _token_cache["token"] = None
        _token_cache["expires_at"] = 0
        
        with respx.mock:
            respx.post(IGDB_TOKEN_URL).mock(return_value=httpx.Response(
                200,
                json={"access_token": "test-token-123", "expires_in": 3600}
            ))
            
            token = await get_igdb_token()
            assert token == "test-token-123"
            assert _token_cache["token"] == "test-token-123"
            assert _token_cache["expires_at"] > 0

    async def test_get_igdb_token_returns_cached_token(self):
        from api.igdb import get_igdb_token, _token_cache
        import time
        
        # Set valid cached token
        _token_cache["token"] = "cached-token"
        _token_cache["expires_at"] = time.time() + 1800
        
        with respx.mock:
            # Should NOT make a request if cache is valid
            token = await get_igdb_token()
            assert token == "cached-token"

    async def test_get_igdb_token_refreshes_expired_cache(self):
        from api.igdb import get_igdb_token, _token_cache, IGDB_TOKEN_URL
        import time
        
        # Set expired cached token
        _token_cache["token"] = "old-token"
        _token_cache["expires_at"] = time.time() - 100
        
        with respx.mock:
            respx.post(IGDB_TOKEN_URL).mock(return_value=httpx.Response(
                200,
                json={"access_token": "new-token", "expires_in": 3600}
            ))
            
            token = await get_igdb_token()
            assert token == "new-token"
            assert _token_cache["token"] == "new-token"


@pytest.mark.asyncio
class TestIGDBQuery:
    async def test_igdb_query_executes_successfully(self):
        from api.igdb import igdb_query, IGDB_API_BASE
        
        with respx.mock:
            respx.post(f"{IGDB_API_BASE}/games").mock(return_value=httpx.Response(
                200,
                json=[{"id": 1234, "name": "Portal 2"}]
            ))
            
            with patch("api.igdb.get_igdb_token", return_value="test-token"):
                results = await igdb_query("games", "fields id,name; where id = 1234;")
                assert len(results) == 1
                assert results[0]["id"] == 1234
                assert results[0]["name"] == "Portal 2"

    async def test_igdb_query_returns_empty_on_non_200(self):
        from api.igdb import igdb_query, IGDB_API_BASE
        
        with respx.mock:
            respx.post(f"{IGDB_API_BASE}/games").mock(return_value=httpx.Response(404))
            
            with patch("api.igdb.get_igdb_token", return_value="test-token"):
                results = await igdb_query("games", "fields id,name; where id = 9999;")
                assert results == []


@pytest.mark.asyncio
class TestIGDBQueryFailures:
    """A real IGDB failure must be distinguishable from "no matches"."""

    async def test_refreshes_the_token_and_retries_once_on_401(self):
        """IGDB can revoke a token before its stated expiry; the cached one
        then 401s on every call until the process restarts."""
        from api.igdb import igdb_query, IGDB_API_BASE, _token_cache

        _token_cache.update({"token": "stale", "expires_at": 9e12})
        with respx.mock:
            route = respx.post(f"{IGDB_API_BASE}/games").mock(side_effect=[
                httpx.Response(401),
                httpx.Response(200, json=[{"id": 1, "name": "Phantasy Star"}]),
            ])
            with patch("api.igdb.acquire_async"), patch(
                "api.igdb.get_igdb_token", side_effect=["stale", "fresh"]
            ):
                results = await igdb_query("games", "fields id;", strict=True)

        assert results == [{"id": 1, "name": "Phantasy Star"}]
        assert route.call_count == 2
        assert _token_cache["token"] is None  # stale token was dropped

    @pytest.mark.parametrize("status,expected", [
        (401, "IgdbUnavailable"),
        (500, "IgdbUnavailable"),
        (429, "HeldBack"),
    ])
    async def test_strict_mode_raises_instead_of_returning_empty(self, status, expected):
        from api import igdb as igdb_module
        from api.igdb import igdb_query, IGDB_API_BASE
        from services.call_policy import HeldBack

        outcome = {"IgdbUnavailable": igdb_module.IgdbUnavailable, "HeldBack": HeldBack}[expected]
        with respx.mock:
            respx.post(f"{IGDB_API_BASE}/games").mock(return_value=httpx.Response(status))
            with (
                patch("api.igdb.acquire_async"), patch("api.igdb.get_igdb_token", return_value="t"),
                patch("api.igdb._sleep", new=AsyncMock()),
            ):
                with pytest.raises(outcome):
                    await igdb_query("games", "fields id;", strict=True)

    async def test_strict_mode_wraps_network_errors(self):
        from api.igdb import igdb_query, IgdbUnavailable, IGDB_API_BASE

        with respx.mock:
            respx.post(f"{IGDB_API_BASE}/games").mock(side_effect=httpx.ConnectError("down"))
            with patch("api.igdb.acquire_async"), patch("api.igdb.get_igdb_token", return_value="t"):
                with pytest.raises(IgdbUnavailable):
                    await igdb_query("games", "fields id;", strict=True)

    async def test_strict_mode_wraps_token_failures(self):
        from api.igdb import igdb_query, IgdbUnavailable

        request = httpx.Request("POST", "https://id.twitch.tv/oauth2/token")
        err = httpx.HTTPStatusError("bad", request=request, response=httpx.Response(403, request=request))
        with patch("api.igdb.get_igdb_token", side_effect=err):
            with pytest.raises(IgdbUnavailable):
                await igdb_query("games", "fields id;", strict=True)

    async def test_default_mode_raises_when_the_network_keeps_failing(self, monkeypatch):
        """Enrichment relies on an exception to record a failure with back-off
        instead of marking the game "no match"."""
        from api.igdb import igdb_query, IGDB_API_BASE, IgdbUnavailable

        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")  # fewer than the streak that starts a rest

        with respx.mock:
            respx.post(f"{IGDB_API_BASE}/games").mock(side_effect=httpx.ConnectError("down"))
            with (
                patch("api.igdb.acquire_async"), patch("api.igdb.get_igdb_token", return_value="t"),
                patch("api.igdb._sleep", new=AsyncMock()),
            ):
                with pytest.raises(IgdbUnavailable):
                    await igdb_query("games", "fields id;")

    async def test_default_mode_still_raises_token_failures(self):
        from api.igdb import igdb_query

        request = httpx.Request("POST", "https://id.twitch.tv/oauth2/token")
        err = httpx.HTTPStatusError("bad", request=request, response=httpx.Response(403, request=request))
        with patch("api.igdb.get_igdb_token", side_effect=err):
            with pytest.raises(httpx.HTTPStatusError):
                await igdb_query("games", "fields id;")

    async def test_unavailable_message_never_contains_the_client_secret(self):
        from api.igdb import igdb_query, IgdbUnavailable

        url = "https://id.twitch.tv/oauth2/token?client_id=abc&client_secret=TOPSECRET"
        request = httpx.Request("POST", url)
        err = httpx.HTTPStatusError(f"403 for url {url}", request=request, response=httpx.Response(403, request=request))
        with patch("api.igdb.get_igdb_token", side_effect=err):
            with pytest.raises(IgdbUnavailable) as info:
                await igdb_query("games", "fields id;", strict=True)

        assert "TOPSECRET" not in str(info.value)
        assert info.value.__cause__ is None

    async def test_default_mode_raises_on_a_server_error_instead_of_reporting_no_match(self):
        from api.igdb import igdb_query, IgdbUnavailable, IGDB_API_BASE

        with respx.mock:
            respx.post(f"{IGDB_API_BASE}/games").mock(return_value=httpx.Response(500))
            with (
                patch("api.igdb.acquire_async"), patch("api.igdb.get_igdb_token", return_value="t"),
                patch("api.igdb._sleep", new=AsyncMock()),
            ):
                with pytest.raises(IgdbUnavailable):
                    await igdb_query("games", "fields id;")

    async def test_search_candidates_passes_strict_to_both_queries(self):
        from api.igdb import search_igdb_candidates

        with patch("api.igdb.igdb_query", return_value=[]) as mock_query:
            await search_igdb_candidates("Phantasy Star", strict=True)

        assert mock_query.call_count == 2
        assert all(c.kwargs["strict"] is True for c in mock_query.call_args_list)


@pytest.mark.asyncio
class TestFindIGDBIDBySteam:
    async def test_finds_igdb_id_for_steam_appid(self):
        from api.igdb import find_igdb_id_by_steam
        
        with patch("api.igdb.igdb_query", return_value=[{"game": 1234, "uid": "570", "external_game_source": 1}]):
            igdb_id = await find_igdb_id_by_steam(570)
            assert igdb_id == 1234

    async def test_returns_none_when_no_mapping_exists(self):
        from api.igdb import find_igdb_id_by_steam

        with patch("api.igdb.igdb_query", return_value=[]):
            igdb_id = await find_igdb_id_by_steam(999999)
            assert igdb_id is None

    async def test_filters_on_external_game_source_not_the_deprecated_category_field(self):
        """
        Regression test for a real production bug: IGDB's `external_games.
        category` field is deprecated and never populated on any row
        (confirmed directly against the live API) — filtering on it meant
        this exact-match lookup silently never matched anything, for any
        game, and every Steam-linked title in the app fell back to fuzzy
        name matching instead. That's how "Stray" ended up matched to the
        unrelated "Stray Cat": both the query sent to IGDB and the field
        checked on the response must use `external_game_source`.
        """
        from api.igdb import find_igdb_id_by_steam

        with patch("api.igdb.igdb_query", return_value=[]) as mock_query:
            await find_igdb_id_by_steam(570)

        query_string = mock_query.call_args.args[1]
        assert "external_game_source = 1" in query_string
        assert "category" not in query_string


@pytest.mark.asyncio
class TestFetchIGDBGame:
    async def test_fetches_game_data(self):
        from api.igdb import fetch_igdb_game
        
        mock_data = {
            "id": 1234,
            "name": "Portal 2",
            "summary": "A puzzle game",
            "genres": [{"name": "Puzzle"}],
            "themes": [{"name": "Science"}],
            "rating": 95.5,
        }
        
        with patch("api.igdb.igdb_query", return_value=[mock_data]):
            game_data = await fetch_igdb_game(1234)
            assert game_data is not None
            assert game_data["id"] == 1234
            assert game_data["name"] == "Portal 2"

    async def test_returns_none_when_game_not_found(self):
        from api.igdb import fetch_igdb_game
        
        with patch("api.igdb.igdb_query", return_value=[]):
            game_data = await fetch_igdb_game(999999)
            assert game_data is None


@pytest.mark.asyncio
class TestSearchIGDBCandidates:
    async def test_returns_every_candidate_for_scoring(self):
        """
        Several candidates come back, not one.

        IGDB's own ordering is not reliable — searching "Cocoon" returns "Jade
        Cocoon: Story of the Tamamayu" first — so the caller scores them rather
        than trusting the top hit.
        """
        from api.igdb import search_igdb_candidates

        results = [{"id": 1, "name": "Jade Cocoon"}, {"id": 2, "name": "Cocoon"}]
        with patch("api.igdb.igdb_query", return_value=results):
            candidates = await search_igdb_candidates("Cocoon")
            assert [c["name"] for c in candidates] == ["Jade Cocoon", "Cocoon"]

    async def test_strips_symbols_that_make_igdb_return_nothing(self):
        """
        Trademark symbols make the search return zero results rather than
        failing. Verified live: the same name with and without them returns 0
        and 8 candidates respectively.
        """
        from api.igdb import search_igdb_candidates

        with patch("api.igdb.igdb_query") as mock_query:
            mock_query.return_value = []
            await search_igdb_candidates("LEGO® Star Wars™: The Skywalker Saga")

            # A `[]` result also triggers the wildcard fallback (a second
            # call) — this test targets the primary `search` call specifically.
            query = mock_query.call_args_list[0][0][1]
            assert "LEGO Star Wars: The Skywalker Saga" in query
            assert "™" not in query and "®" not in query

    async def test_quotes_cannot_break_the_query(self):
        from api.igdb import search_igdb_candidates

        with patch("api.igdb.igdb_query") as mock_query:
            mock_query.return_value = []
            await search_igdb_candidates('Game with "quotes"')

            # A `[]` result also triggers the wildcard fallback (a second
            # call) — this test targets the primary `search` call specifically.
            search_line = [
                line for line in mock_query.call_args_list[0][0][1].split("\n") if "search" in line
            ][0]
            assert search_line.count('"') == 2  # only the ones wrapping the term

    async def test_returns_an_empty_list_when_nothing_matches(self):
        from api.igdb import search_igdb_candidates

        with patch("api.igdb.igdb_query", return_value=[]):
            assert await search_igdb_candidates("Nonexistent Game") == []

    async def test_falls_back_to_a_wildcard_match_when_search_finds_nothing(self):
        """
        IGDB's `search` operator returns zero results for a query ending
        in an incomplete word ("Star Wars Zero Compa"), even though the
        very next keystroke ("...Company") matches correctly.
        `where name ~ *"..."*` is a substring filter IGDB also supports —
        it has no relevance ranking of its own, so this only kicks in once
        `search` has already come up empty.
        """
        from api.igdb import search_igdb_candidates

        fallback_hit = [{"id": 340113, "name": "Star Wars Zero Company"}]
        with patch("api.igdb.igdb_query", side_effect=[[], fallback_hit]) as mock_query:
            results = await search_igdb_candidates("Star Wars Zero Compa")

        assert results == fallback_hit
        assert mock_query.call_count == 2

        fallback_query = mock_query.call_args_list[1].args[1]
        assert 'where name ~ *"Star Wars Zero Compa"*' in fallback_query
        assert "sort" in fallback_query

    async def test_does_not_fall_back_when_search_already_found_something(self):
        """The wildcard fallback only exists to cover `search`'s zero-result
        case — it must not run (and cost an extra request) when `search`
        already returned candidates, however few."""
        from api.igdb import search_igdb_candidates

        with patch("api.igdb.igdb_query", return_value=[{"id": 1, "name": "Cocoon"}]) as mock_query:
            await search_igdb_candidates("Cocoon")

        assert mock_query.call_count == 1

    async def test_requests_more_than_eight_candidates_by_default(self):
        """
        Regression test for a real production mismatch: searching "Stray"
        placed the actual game (a well-known, popular title) 9th, behind
        eight loosely-related "Stray ___" results — IGDB's own search
        ranking does not prioritize an exact title match. limit=8 cut the
        candidate list off right before it, so best_match() never even saw
        the real match and picked a wrong one ("Stray Cat") instead.
        """
        from api.igdb import search_igdb_candidates

        with patch("api.igdb.igdb_query", return_value=[]) as mock_query:
            await search_igdb_candidates("Stray")

        # A `[]` result also triggers the wildcard fallback (a second call) —
        # this test targets the primary `search` call specifically.
        query_string = mock_query.call_args_list[0].args[1]
        limit_line = [line for line in query_string.split("\n") if "limit" in line][0]
        limit = int(limit_line.strip().rstrip(";").split()[-1])
        assert limit > 8

    async def test_the_real_match_beyond_position_eight_wins_over_a_closer_ranked_decoy(self):
        """
        End-to-end reproduction of the "Stray" -> "Stray Cat" mismatch: with
        a large enough candidate pool, best_match must still pick the exact
        title over IGDB's own (non-exact-match-aware) top-ranked result.
        """
        from api.igdb import search_igdb_candidates
        from services import igdb_match

        candidates = (
            [{"id": 220508, "name": "Stray Cat"}]
            + [{"id": i, "name": f"Stray Decoy {i}"} for i in range(7)]
            + [{"id": 110248, "name": "Stray"}]
        )
        with patch("api.igdb.igdb_query", return_value=candidates):
            results = await search_igdb_candidates("Stray")

        best, confidence, method = igdb_match.best_match("Stray", results, release_year=None)
        assert best["id"] == 110248
        assert method == "name_exact"


class TestParseIGDBData:
    """Sync tests for IGDB data parsing (no async)."""

    def test_parses_complete_game_data(self):
        from api.igdb import parse_igdb_data
        
        igdb_data = {
            "id": 1234,
            "summary": "A puzzle platformer",
            "genres": [{"name": "Puzzle"}, {"name": "Platform"}],
            "themes": [{"name": "Science"}],
            "game_modes": [{"name": "Single player"}],
            "player_perspectives": [{"name": "First person"}],
            "platforms": [{"id": 6, "name": "PC (Microsoft Windows)"}, {"id": 167, "name": "PlayStation 5"}],
            "involved_companies": [
                {"developer": True, "company": {"name": "Valve"}},
                {"publisher": True, "company": {"name": "Valve"}},
            ],
            "rating": 95.5,
            "rating_count": 1200,
            "aggregated_rating": 93.0,
            "first_release_date": 1303171200,  # 2011-04-19
            "category": 0,
            "age_ratings": [{"rating": 3}],
            "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/art.jpg", "width": 1920, "height": 1080}],
            "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/cover.jpg"},
        }

        parsed = parse_igdb_data(igdb_data)
        assert parsed["igdb_id"] == 1234
        assert parsed["description"] == "A puzzle platformer"
        assert parsed["genres"] == ["Puzzle", "Platform"]
        assert parsed["themes"] == ["Science"]
        assert parsed["game_modes"] == ["Single player"]
        assert parsed["player_perspectives"] == ["First person"]
        assert parsed["igdb_platforms"] == ["PC (Microsoft Windows)", "PlayStation 5"]
        assert parsed["developer"] == "Valve"
        assert parsed["publisher"] == "Valve"
        assert parsed["release_year"] == 2011
        assert parsed["igdb_rating"] == 95.5
        assert parsed["igdb_rating_count"] == 1200
        assert parsed["igdb_aggregated_rating"] == 93.0
        assert parsed["category"] == 0
        assert parsed["age_ratings"] == [3]
        assert parsed["igdb_artwork_url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/art.jpg"
        assert parsed["igdb_cover_url"] == "https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg"

    def test_handles_missing_optional_fields(self):
        from api.igdb import parse_igdb_data
        
        minimal_data = {"id": 1234}
        
        parsed = parse_igdb_data(minimal_data)
        assert parsed["igdb_id"] == 1234
        assert parsed["genres"] == []
        assert parsed["themes"] == []
        assert parsed["igdb_platforms"] == []
        assert parsed["developer"] is None
        assert parsed["publisher"] is None
        assert parsed["release_year"] is None
        assert parsed["igdb_artwork_url"] is None
        assert parsed["igdb_cover_url"] is None

    def test_handles_age_ratings_as_integers(self):
        from api.igdb import parse_igdb_data

        igdb_data = {
            "id": 1234,
            "age_ratings": [3, 6, 8],  # Raw integers instead of objects
        }

        parsed = parse_igdb_data(igdb_data)
        assert parsed["age_ratings"] == [3, 6, 8]

    def test_dlcs_and_expansions_combine_into_igdb_dlc_ids(self):
        from api.igdb import parse_igdb_data

        parsed = parse_igdb_data({"id": 1234, "dlcs": [10, 20], "expansions": [30]})
        assert parsed["igdb_dlc_ids"] == [10, 20, 30]

    def test_no_dlcs_or_expansions_leaves_igdb_dlc_ids_none(self):
        from api.igdb import parse_igdb_data

        parsed = parse_igdb_data({"id": 1234})
        assert parsed["igdb_dlc_ids"] is None


@pytest.mark.asyncio
class TestEnrichGameHeaderImage:
    """
    Steam's header is a wide banner; IGDB's cover is a portrait box art —
    visually different shapes, not interchangeable. An earlier version of
    this enrichment path gap-filled a missing header_image with IGDB's
    portrait cover anyway ("something is better than nothing") — actively
    wrong: every consumer renders header_image with a blind landscape
    object-cover crop, so a portrait
    cover in that slot renders as a badly-cropped sliver, worse than the
    placeholder shown for a null header_image. IGDB's cover is never used
    to fill header_image at all now — only a genuinely landscape source
    (Steam's own sync, a platform tile) ever populates it.
    """

    async def test_a_confident_match_does_not_fill_header_image_from_igdbs_cover(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import enrich_game

        game = make_game(db, steam_appid=None, name="Hollow Knight", igdb_enriched_at=None, header_image=None)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 1234, "name": "Hollow Knight",
                "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/abc.jpg"},
            }]):
                await enrich_game(game, db)

        assert game.header_image is None

    async def test_a_confident_match_fills_igdb_cover_url_instead(self, db: Session):
        """Removing IGDB's cover from header_image (the test above) broke
        GameCard's
        portrait grid (Library/Catalog — every real caller renders it with
        usePortraitCover=true), which relied on header_image as its
        portrait fallback for a non-Steam game. igdb_cover_url gives that
        data its own, correctly-shaped home instead of just deleting it."""
        from tests.conftest import make_game
        from api.igdb import enrich_game

        game = make_game(db, steam_appid=None, name="Hollow Knight", igdb_enriched_at=None, header_image=None)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 1234, "name": "Hollow Knight",
                "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/abc.jpg"},
            }]):
                await enrich_game(game, db)

        assert game.igdb_cover_url == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"
        assert game.header_image is None

    async def test_a_confident_match_also_fills_in_the_widescreen_artwork(self, db: Session):
        """The wide artwork isn't aliased onto header_image (unlike the cover
        fallback above) — it's its own field, so it can be used for the
        hero image without header_image's "banner or box art" ambiguity."""
        from tests.conftest import make_game
        from api.igdb import enrich_game

        game = make_game(db, steam_appid=None, name="Hollow Knight", igdb_enriched_at=None, header_image=None)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 1234, "name": "Hollow Knight",
                "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/wide.jpg", "width": 1920, "height": 1080}],
            }]):
                await enrich_game(game, db)

        assert game.igdb_artwork_url == "https://images.igdb.com/igdb/image/upload/t_1080p/wide.jpg"
        assert game.igdb_artwork_width == 1920
        assert game.igdb_artwork_height == 1080

    async def test_an_existing_header_image_is_never_replaced(self, db: Session):
        """The regression this guards against: Steam's banner must survive
        a re-enrichment pass even when IGDB also has a cover to offer."""
        from tests.conftest import make_game
        from api.igdb import enrich_game

        steam_banner = "https://cdn.cloudflare.steamstatic.com/steam/apps/367520/header.jpg"
        game = make_game(db, steam_appid=367520, name="Hollow Knight", igdb_enriched_at=None, header_image=steam_banner)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=1234):
            with patch("api.igdb.fetch_igdb_game", return_value={
                "id": 1234, "name": "Hollow Knight",
                "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/different.jpg"},
            }):
                await enrich_game(game, db)

        assert game.header_image == steam_banner

    async def test_no_cover_from_igdb_leaves_an_existing_image_alone(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import enrich_game

        game = make_game(db, steam_appid=570, name="Dota 2", igdb_enriched_at=None, header_image="https://example.invalid/dota2.jpg")

        with patch("api.igdb.find_igdb_id_by_steam", return_value=1234):
            with patch("api.igdb.fetch_igdb_game", return_value={"id": 1234, "name": "Dota 2"}):
                await enrich_game(game, db)

        assert game.header_image == "https://example.invalid/dota2.jpg"


class TestEnrichGame:
    async def test_enriches_game_via_steam_mapping(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import enrich_game
        
        game = make_game(db, steam_appid=570, name="Dota 2", igdb_enriched_at=None)
        
        mock_igdb_data = {
            "id": 1234,
            "name": "Dota 2",
            "summary": "MOBA game",
            "genres": [{"name": "MOBA"}],
            "rating": 85.0,
        }
        
        with patch("api.igdb.find_igdb_id_by_steam", return_value=1234):
            with patch("api.igdb.fetch_igdb_game", return_value=mock_igdb_data):
                success = await enrich_game(game, db)

                assert success is game
                assert game.igdb_id == 1234
                assert game.description == "MOBA game"
                assert game.genres == ["MOBA"]
                assert game.igdb_rating == 85.0
                assert game.igdb_enriched_at is not None

    async def test_enriches_game_via_name_search_when_no_steam_mapping(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import enrich_game
        
        game = make_game(db, steam_appid=999999, name="Obscure Game", igdb_enriched_at=None)
        
        mock_igdb_data = {
            "id": 5678,
            "name": "Obscure Game",
            "summary": "An indie game",
            "genres": [{"name": "Indie"}],
        }
        
        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[mock_igdb_data]):
                success = await enrich_game(game, db)

                assert success is game
                assert game.igdb_id == 5678
                # a name match is recorded as such, never as an exact id lookup
                assert game.igdb_match_method == "name_exact"
                assert game.igdb_match_confidence == 1.0

    async def test_marks_enriched_when_no_data_found(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import enrich_game
        
        game = make_game(db, steam_appid=999999, name="Unknown Game", igdb_enriched_at=None)
        
        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[]):
                success = await enrich_game(game, db)

                assert success is None
                assert game.igdb_enriched_at is not None
                assert game.igdb_match_method == "none"
                assert game.igdb_id is None


@pytest.mark.asyncio
class TestEnrichmentRefusesToDestroyLibraryEntries:
    """
    An IGDB match that lands on a game you already own is normally folded
    together. When both rows are things Steam lists separately, folding them
    deletes a library entry — which is what took "Ori and the Blind Forest" and
    "Life is Strange 2" out of a 212-game library during a backfill.
    """

    async def _owned_steam_game(self, db, user, name, appid):
        import platforms
        from models import Game, GamePlatformRef, UserGame
        from services import library_rollup

        game = Game(name=name, steam_appid=appid)
        db.add(game)
        db.flush()
        db.add(GamePlatformRef(game_id=game.id, platform=platforms.STEAM,
                               platform_game_id=str(appid)))
        entry = UserGame(user_id=user.id, game_id=game.id)
        db.add(entry)
        db.flush()
        library_rollup.upsert_source(db, entry, platforms.STEAM, playtime_minutes=60)
        db.commit()
        return game

    async def test_both_games_survive(self, db: Session):
        from api.igdb import enrich_game
        from models import Game, UserGame
        from tests.conftest import make_user

        user = make_user(db)
        definitive = await self._owned_steam_game(
            db, user, "Ori and the Blind Forest: Definitive Edition", 387290
        )
        definitive.igdb_id = 19456
        db.commit()
        base = await self._owned_steam_game(db, user, "Ori and the Blind Forest", 261570)

        # IGDB resolves the base game to the definitive edition's record.
        with patch("api.igdb.find_igdb_id_by_steam", return_value=19456):
            with patch("api.igdb.fetch_igdb_game", return_value={
                "id": 19456,
                "name": "Ori and the Blind Forest: Definitive Edition",
                "genres": [{"name": "Platform"}],
            }):
                await enrich_game(base, db)

        assert db.query(Game).count() == 2
        assert db.query(UserGame).count() == 2

    async def test_the_steam_app_id_is_kept(self, db: Session):
        """Losing it made the next sync rebuild the row it had just removed."""
        from api.igdb import enrich_game
        from models import GamePlatformRef
        from tests.conftest import make_user

        user = make_user(db)
        definitive = await self._owned_steam_game(
            db, user, "Ori and the Blind Forest: Definitive Edition", 387290
        )
        definitive.igdb_id = 19456
        db.commit()
        base = await self._owned_steam_game(db, user, "Ori and the Blind Forest", 261570)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=19456):
            with patch("api.igdb.fetch_igdb_game", return_value={"id": 19456, "name": "Ori"}):
                await enrich_game(base, db)

        ids = {r.platform_game_id for r in db.query(GamePlatformRef).all()}
        assert ids == {"387290", "261570"}

    async def test_the_refusal_is_recorded_on_the_game(self, db: Session):
        from api.igdb import enrich_game
        from tests.conftest import make_user

        user = make_user(db)
        definitive = await self._owned_steam_game(
            db, user, "Ori and the Blind Forest: Definitive Edition", 387290
        )
        definitive.igdb_id = 19456
        db.commit()
        base = await self._owned_steam_game(db, user, "Ori and the Blind Forest", 261570)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=19456):
            with patch("api.igdb.fetch_igdb_game", return_value={
                "id": 19456, "name": "Ori", "genres": [{"name": "Platform"}],
            }):
                await enrich_game(base, db)

        assert base.igdb_match_method == "conflict"
        # The id belongs to the row already holding it — taking it would break
        # the unique index — but the descriptive metadata is still applied.
        assert base.igdb_id is None
        assert base.genres == ["Platform"]

    async def test_an_unowned_duplicate_is_still_merged(self, db: Session):
        """The guard must not stop the deduplication it was added alongside."""
        from api.igdb import enrich_game
        from models import Game
        from tests.conftest import make_game, make_user

        user = make_user(db)
        make_game(db, steam_appid=None, name="Hades", igdb_id=113112)
        owned = await self._owned_steam_game(db, user, "Hades", 1145360)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=113112):
            with patch("api.igdb.fetch_igdb_game", return_value={"id": 113112, "name": "Hades"}):
                await enrich_game(owned, db)

        assert db.query(Game).count() == 1


@pytest.mark.asyncio
class TestEnrichmentMergesEditionsViaVersionParent:
    """
    A platform sync has no notion of "edition" — it reports whatever name the
    store lists, which for some platforms is the base game even when what a
    person actually owns, and already added by hand, is a specific edition.
    IGDB then resolves the synced row to the base game's own, genuinely
    different id, so the exact-igdb_id merge in
    TestEnrichmentRefusesToDestroyLibraryEntries finds nothing and a second
    row for the same real purchase survives forever. `igdb_version_parent`
    is the one signal that still ties the two together.
    """

    async def _owned_game(self, db, user, name, *, platform, platform_id, steam_appid=None, **kwargs):
        from models import Game, UserGame
        from services import library_rollup

        game = Game(name=name, steam_appid=steam_appid, **kwargs)
        db.add(game)
        db.flush()
        entry = UserGame(user_id=user.id, game_id=game.id)
        db.add(entry)
        db.flush()
        library_rollup.upsert_source(
            db, entry, platform, platform_game_id=platform_id, playtime_minutes=60,
        )
        db.commit()
        return game

    async def test_a_synced_base_game_merges_into_an_already_owned_edition(self, db: Session):
        import platforms
        from api.igdb import enrich_game
        from models import Game, UserGame
        from tests.conftest import make_user

        user = make_user(db)
        edition = await self._owned_game(
            db, user, "Example Game: Deluxe Edition",
            platform=platforms.STEAM, platform_id="111", steam_appid=111,
            igdb_id=222, igdb_version_parent=100,
        )
        # Not owned on Steam — this is what a *different* platform's sync
        # produced, unable to see the edition already added by hand.
        base = await self._owned_game(
            db, user, "Example Game", platform=platforms.PLAYSTATION, platform_id="abc",
        )

        # IGDB resolves the base-titled row to the base game's own record —
        # a real, different id, related to the edition only through
        # version_parent.
        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 100, "name": "Example Game", "genres": [{"name": "Adventure"}],
            }]):
                result = await enrich_game(base, db)

        assert db.query(Game).count() == 1
        assert db.query(UserGame).count() == 1
        assert result.id == edition.id

    async def test_the_edition_keeps_its_own_name_and_id_not_the_base_games(self, db: Session):
        import platforms
        from api.igdb import enrich_game
        from tests.conftest import make_user

        user = make_user(db)
        edition = await self._owned_game(
            db, user, "Example Game: Deluxe Edition",
            platform=platforms.STEAM, platform_id="111", steam_appid=111,
            igdb_id=222, igdb_version_parent=100,
        )
        base = await self._owned_game(
            db, user, "Example Game", platform=platforms.PLAYSTATION, platform_id="abc",
        )

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 100, "name": "Example Game", "genres": [{"name": "Adventure"}],
            }]):
                result = await enrich_game(base, db)

        # The survivor is the edition someone actually owns — a record
        # describing the coarser base game it was resolved from must not
        # overwrite the identity of the row that won.
        assert result.igdb_id == 222
        assert result.name == "Example Game: Deluxe Edition"

    async def test_both_platform_ownership_records_land_on_one_library_entry(self, db: Session):
        import platforms
        from models import UserGame, UserGameSource
        from api.igdb import enrich_game
        from tests.conftest import make_user

        user = make_user(db)
        await self._owned_game(
            db, user, "Example Game: Deluxe Edition",
            platform=platforms.STEAM, platform_id="111", steam_appid=111,
            igdb_id=222, igdb_version_parent=100,
        )
        base = await self._owned_game(
            db, user, "Example Game", platform=platforms.PLAYSTATION, platform_id="abc",
        )

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{"id": 100, "name": "Example Game"}]):
                await enrich_game(base, db)

        surviving = db.query(UserGame).one()
        sources = {
            (s.platform, s.platform_game_id)
            for s in db.query(UserGameSource).filter_by(user_game_id=surviving.id).all()
        }
        assert sources == {(platforms.STEAM, "111"), (platforms.PLAYSTATION, "abc")}

    async def test_a_freshly_matched_edition_absorbs_an_already_matched_base_game(self, db: Session):
        """The relationship works in either direction: an edition can be the
        row currently being resolved, with the base game already sitting in
        the library under its own id."""
        import platforms
        from api.igdb import enrich_game
        from models import Game, UserGame
        from tests.conftest import make_user

        user = make_user(db)
        base = await self._owned_game(
            db, user, "Example Game", platform=platforms.STEAM, platform_id="333",
            steam_appid=333, igdb_id=100,
        )
        edition = await self._owned_game(
            db, user, "Example Game: Deluxe Edition",
            platform=platforms.PLAYSTATION, platform_id="abc",
        )

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 222, "name": "Example Game: Deluxe Edition",
                "genres": [{"name": "Adventure"}], "version_parent": 100,
            }]):
                result = await enrich_game(edition, db)

        assert db.query(Game).count() == 1
        assert db.query(UserGame).count() == 1
        assert result.id == edition.id
        assert result.igdb_id == 222
        assert result.genres == ["Adventure"]

    async def test_owned_separately_on_the_same_platform_still_blocks_the_merge(self, db: Session):
        """The existing same-platform-different-ids guard applies here too —
        a base game and an edition bought as two separate real purchases on
        one platform must not lose a library entry to this either."""
        import platforms
        from api.igdb import enrich_game
        from models import Game
        from tests.conftest import make_user

        user = make_user(db)
        edition = await self._owned_game(
            db, user, "Example Game: Deluxe Edition",
            platform=platforms.STEAM, platform_id="111", steam_appid=111,
            igdb_id=222, igdb_version_parent=100,
        )
        # Owned on the SAME platform as the edition, under a different id —
        # two real purchases, not one game reported two ways.
        base = await self._owned_game(
            db, user, "Example Game", platform=platforms.STEAM, platform_id="333", steam_appid=333,
        )

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 100, "name": "Example Game", "genres": [{"name": "Adventure"}],
            }]):
                await enrich_game(base, db)

        assert db.query(Game).count() == 2
        assert base.igdb_match_method == "conflict"
        assert base.igdb_id is None
        assert base.genres == ["Adventure"]
        assert edition.igdb_id == 222


@pytest.mark.asyncio
class TestAutoMergeHistorySnapshot:
    """Automatic merges in `_apply_igdb_match` snapshot into `merge_history`
    with `merge_source="auto"` for every owning user."""

    async def _owned_game(self, db, user, name, *, platform, platform_id, steam_appid=None, **kwargs):
        from models import Game, GamePlatformRef, UserGame
        from services import library_rollup

        game = Game(name=name, steam_appid=steam_appid, **kwargs)
        db.add(game)
        db.flush()
        db.add(GamePlatformRef(game_id=game.id, platform=platform, platform_game_id=platform_id))
        entry = UserGame(user_id=user.id, game_id=game.id)
        db.add(entry)
        db.flush()
        library_rollup.upsert_source(
            db, entry, platform, platform_game_id=platform_id, playtime_minutes=60,
        )
        db.commit()
        return game

    async def test_auto_merge_records_history_and_can_be_undone(self, db: Session):
        import platforms
        from api.igdb import enrich_game
        from models import Game, MergeHistory, UserGame, UserGameSource
        from services import game_merge
        from tests.conftest import make_user

        user = make_user(db)
        edition = await self._owned_game(
            db, user, "Example Game: Deluxe Edition",
            platform=platforms.STEAM, platform_id="111", steam_appid=111,
            igdb_id=222, igdb_version_parent=100,
        )
        edition_id = edition.id
        base = await self._owned_game(
            db, user, "Example Game", platform=platforms.PLAYSTATION, platform_id="abc",
        )
        base_id = base.id

        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=[{
                "id": 100, "name": "Example Game", "genres": [{"name": "Adventure"}],
            }]):
                await enrich_game(base, db)

        assert db.query(Game).count() == 1
        assert db.query(UserGame).count() == 1

        records = db.query(MergeHistory).filter_by(user_id=user.id).all()
        assert len(records) == 1
        record = records[0]
        assert record.merge_source == "auto"
        assert record.winner_game_id == edition_id
        assert record.loser_game_id == base_id
        assert record.winner_name == "Example Game: Deluxe Edition"
        assert record.loser_name == "Example Game"
        assert record.undone_at is None
        assert record.snapshot_json is not None

        undo_result = game_merge.undo_merge(db, user.id, record.id)
        db.commit()

        assert undo_result.undone_at is not None
        assert db.query(Game).count() == 2
        assert db.query(UserGame).count() == 2
        restored_sources = {
            (s.platform, s.platform_game_id)
            for s in db.query(UserGameSource).all()
        }
        assert restored_sources == {(platforms.STEAM, "111"), (platforms.PLAYSTATION, "abc")}
        db.refresh(record)
        assert record.undone_at is not None

    async def test_auto_merge_prunes_expired_history_for_owner(self, db: Session):
        from datetime import timedelta
        import platforms
        from api.igdb import enrich_game
        from models import MergeHistory
        from tests.conftest import make_game, make_user

        user = make_user(db)
        user.merge_history_retention_days = 30
        db.commit()

        now = datetime.now(timezone.utc)
        expired = MergeHistory(
            user_id=user.id,
            winner_game_id=9001,
            loser_game_id=9002,
            winner_name="Old Winner",
            loser_name="Old Loser",
            merge_source="auto",
            snapshot_json={"loser_game": {"name": "Old Loser"}},
            created_at=now - timedelta(days=45),
        )
        fresh = MergeHistory(
            user_id=user.id,
            winner_game_id=9003,
            loser_game_id=9004,
            winner_name="Fresh Winner",
            loser_name="Fresh Loser",
            merge_source="manual",
            snapshot_json={"loser_game": {"name": "Fresh Loser"}},
            created_at=now - timedelta(days=5),
        )
        db.add_all([expired, fresh])
        db.commit()
        expired_id, fresh_id = expired.id, fresh.id

        make_game(db, steam_appid=None, name="Hades", igdb_id=113112)
        owned = await self._owned_game(
            db, user, "Hades",
            platform=platforms.STEAM, platform_id="1145360", steam_appid=1145360,
        )

        with patch("api.igdb.find_igdb_id_by_steam", return_value=113112):
            with patch("api.igdb.fetch_igdb_game", return_value={"id": 113112, "name": "Hades"}):
                await enrich_game(owned, db)

        remaining_ids = {r.id for r in db.query(MergeHistory).filter_by(user_id=user.id).all()}
        assert expired_id not in remaining_ids
        assert fresh_id in remaining_ids
        assert len(remaining_ids) == 2

    async def test_catalog_only_auto_merge_creates_no_history_row(self, db: Session):
        from api.igdb import enrich_game
        from models import Game, MergeHistory
        from tests.conftest import make_game

        make_game(db, steam_appid=None, name="Catalog Winner", igdb_id=55555)
        loser = make_game(db, steam_appid=77777, name="Catalog Loser", igdb_id=None)

        with patch("api.igdb.find_igdb_id_by_steam", return_value=55555):
            with patch("api.igdb.fetch_igdb_game", return_value={"id": 55555, "name": "Catalog Winner"}):
                await enrich_game(loser, db)

        assert db.query(Game).count() == 1
        assert db.query(MergeHistory).count() == 0

    async def test_blocked_conflict_creates_no_history_row(self, db: Session):
        import platforms
        from api.igdb import enrich_game
        from models import Game, MergeHistory
        from tests.conftest import make_user

        user = make_user(db)
        definitive = await self._owned_game(
            db, user, "Ori and the Blind Forest: Definitive Edition",
            platform=platforms.STEAM, platform_id="387290", steam_appid=387290,
        )
        definitive.igdb_id = 19456
        db.commit()
        base = await self._owned_game(
            db, user, "Ori and the Blind Forest",
            platform=platforms.STEAM, platform_id="261570", steam_appid=261570,
        )

        with patch("api.igdb.find_igdb_id_by_steam", return_value=19456):
            with patch("api.igdb.fetch_igdb_game", return_value={"id": 19456, "name": "Ori"}):
                await enrich_game(base, db)

        assert db.query(Game).count() == 2
        assert base.igdb_match_method == "conflict"
        assert db.query(MergeHistory).count() == 0


@pytest.mark.asyncio
class TestEnrichGameEndpoint:
    async def test_enriches_game_successfully(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        game = make_game(db, steam_appid=570, name="Dota 2", igdb_enriched_at=None)
        
        mock_igdb_data = {
            "id": 1234,
            "name": "Dota 2",
            "summary": "MOBA game",
            "genres": [{"name": "MOBA"}],
            "rating": 85.0,
        }
        
        with patch("api.igdb.find_igdb_id_by_steam", return_value=1234):
            with patch("api.igdb.fetch_igdb_game", return_value=mock_igdb_data):
                response = await client.post("/internal/igdb/enrich/570")
                assert response.status_code == 200
                data = response.json()
                assert data["success"] is True
                assert data["steam_appid"] == 570

    async def test_returns_404_when_game_not_found(self, client: AsyncClient):
        response = await client.post("/internal/igdb/enrich/999999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    async def test_returns_success_false_when_no_igdb_data(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        game = make_game(db, steam_appid=999999, name="Unknown", igdb_enriched_at=None)
        
        with patch("api.igdb.find_igdb_id_by_steam", return_value=None):
            with patch("api.igdb.search_igdb_candidates", return_value=None):
                response = await client.post("/internal/igdb/enrich/999999")
                assert response.status_code == 200
                data = response.json()
                assert data["success"] is False


@pytest.mark.asyncio
class TestEnrichAllGames:
    async def test_enriches_up_to_50_unenriched_games(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        # Create 60 unenriched games. Steam app ids start at 1, not 0 — a
        # real one is never falsy, but `enrich_game`'s `if game.steam_appid:`
        # check would silently mistreat an id of 0 as "no Steam id" and fall
        # through to the (here, unmocked) name-search path.
        for i in range(1, 61):
            make_game(db, steam_appid=i, name=f"Game {i}", igdb_enriched_at=None)
        
        mock_igdb_data = {
            "id": 1234,
            "name": "Test Game",
            "genres": [{"name": "Action"}],
        }
        
        with patch("api.igdb.find_igdb_id_by_steam", return_value=1234):
            with patch("api.igdb.fetch_igdb_game", return_value=mock_igdb_data):
                response = await client.post("/internal/igdb/enrich-all")
                assert response.status_code == 200
                data = response.json()
                assert data["enriched"] == 50
                assert len(data["results"]) == 50

    async def test_returns_empty_when_all_games_enriched(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        # All games already enriched
        make_game(db, steam_appid=570, igdb_enriched_at=datetime.now(timezone.utc))
        
        response = await client.post("/internal/igdb/enrich-all")
        assert response.status_code == 200
        data = response.json()
        assert data["enriched"] == 0
        assert data["results"] == []

    async def test_reports_success_and_failures(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        game1 = make_game(db, steam_appid=570, name="Dota 2", igdb_enriched_at=None)
        game2 = make_game(db, steam_appid=730, name="CS2", igdb_enriched_at=None)
        
        async def mock_enrich(game, db, **kwargs):
            # First game succeeds, second fails
            if game.steam_appid == 570:
                game.igdb_id = 1234
                game.igdb_enriched_at = datetime.now(timezone.utc)
                db.commit()
                return game
            return None
        
        with patch("api.igdb.enrich_game", side_effect=mock_enrich):
            response = await client.post("/internal/igdb/enrich-all")
            assert response.status_code == 200
            data = response.json()
            assert data["enriched"] == 2
            assert data["results"][0]["success"] is True
            assert data["results"][1]["success"] is False


class TestParseIgdbSlug:
    """
    "https://www.igdb.com/games/stray" -> "stray" — the handle the
    manual-match modal turns a pasted link into.
    """

    def test_extracts_the_slug(self):
        from api.igdb import parse_igdb_slug

        assert parse_igdb_slug("https://www.igdb.com/games/stray") == "stray"
        assert parse_igdb_slug("https://www.igdb.com/games/critter-cafe") == "critter-cafe"

    def test_ignores_a_trailing_path_or_query(self):
        from api.igdb import parse_igdb_slug

        assert parse_igdb_slug("https://www.igdb.com/games/stray/screenshots") == "stray"
        assert parse_igdb_slug("https://www.igdb.com/games/stray?utm=share") == "stray"

    def test_is_case_insensitive_on_the_host_but_lowercases_the_slug(self):
        from api.igdb import parse_igdb_slug

        assert parse_igdb_slug("https://www.IGDB.com/games/Stray") == "stray"

    def test_not_an_igdb_url_returns_none(self):
        from api.igdb import parse_igdb_slug

        assert parse_igdb_slug("https://store.steampowered.com/app/1332010") is None
        assert parse_igdb_slug("") is None
        assert parse_igdb_slug(None) is None


@pytest.mark.asyncio
class TestFetchIgdbGameBySlug:
    async def test_fetches_by_slug(self):
        from api.igdb import fetch_igdb_game_by_slug

        mock_data = {"id": 110248, "name": "Stray"}
        with patch("api.igdb.igdb_query", return_value=[mock_data]) as mock_query:
            game_data = await fetch_igdb_game_by_slug("stray")
            assert game_data == mock_data
            query = mock_query.call_args[0][1]
            assert 'where slug = "stray"' in query

    async def test_returns_none_when_no_game_has_that_slug(self):
        from api.igdb import fetch_igdb_game_by_slug

        with patch("api.igdb.igdb_query", return_value=[]):
            assert await fetch_igdb_game_by_slug("not-a-real-slug") is None


@pytest.mark.asyncio
class TestApplyManualIgdbMatch:
    """
    The fallback for a game automatic search/scoring couldn't place: a user
    found the real igdb.com page themselves and pastes the link. Trusted at
    full confidence, same as an exact Steam-appid hit — a human already did
    the matching that `best_match()` normally does.
    """

    async def test_a_valid_link_matches_at_full_confidence(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import apply_manual_igdb_match

        game = make_game(db, steam_appid=None, name="Some Xbox Listing", igdb_enriched_at=None,
                          igdb_match_method="none")
        mock_data = {"id": 110248, "name": "Stray", "genres": [{"name": "Adventure"}]}

        with patch("api.igdb.fetch_igdb_game_by_slug", return_value=mock_data):
            result = await apply_manual_igdb_match(game, db, "https://www.igdb.com/games/stray")

        assert result.igdb_id == 110248
        assert result.igdb_match_method == "manual"
        assert result.igdb_match_confidence == 1.0
        assert result.genres == ["Adventure"]

    async def test_a_url_that_is_not_an_igdb_link_is_rejected(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import apply_manual_igdb_match, IgdbUrlError

        game = make_game(db, name="Some Game", igdb_enriched_at=None)

        with pytest.raises(IgdbUrlError):
            await apply_manual_igdb_match(game, db, "https://store.steampowered.com/app/1332010")

    async def test_a_slug_with_no_matching_igdb_game_is_rejected(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import apply_manual_igdb_match, IgdbUrlError

        game = make_game(db, name="Some Game", igdb_enriched_at=None)

        with patch("api.igdb.fetch_igdb_game_by_slug", return_value=None):
            with pytest.raises(IgdbUrlError):
                await apply_manual_igdb_match(game, db, "https://www.igdb.com/games/not-a-real-slug")

    async def test_a_rejected_url_leaves_the_game_untouched(self, db: Session):
        from tests.conftest import make_game
        from api.igdb import apply_manual_igdb_match, IgdbUrlError

        game = make_game(db, name="Some Game", igdb_enriched_at=None, igdb_match_method="none")

        with pytest.raises(IgdbUrlError):
            await apply_manual_igdb_match(game, db, "not a url at all")

        assert game.igdb_id is None
        assert game.igdb_match_method == "none"
