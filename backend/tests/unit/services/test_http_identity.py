"""
The User-Agent every outbound client sends (specs/platform-call-safety.md, Phase 6).

`NextGame/<version> (+<repository URL>)`: it names the app and where to reach its maintainers
and carries nothing about the person running it. Nintendo and PlayStation keep the strings their
routes need.
"""
import json
import os
import pathlib
import re
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import respx

from services import http_identity

FORMAT = re.compile(r"^NextGame/\d+\.\d+\.\d+ \(\+https?://[^\s()]+\)$")
DEFAULT_URL = "https://github.com/lcnunes09/next-game"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.delenv("NG_CALLS_USER_AGENT_URL", raising=False)
    http_identity._warned.clear()


class TestTheString:
    def test_it_follows_the_format(self):
        assert FORMAT.match(http_identity.user_agent())

    def test_the_default_points_at_this_repository(self):
        assert http_identity.user_agent().endswith(f"(+{DEFAULT_URL})")

    def test_a_fork_can_point_it_at_its_own_repository(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_USER_AGENT_URL", "https://github.com/someone/their-fork")
        assert http_identity.user_agent().endswith("(+https://github.com/someone/their-fork)")

    @pytest.mark.parametrize("bad", [
        "not a url", "ftp://example.com/x", "https://user:secret@example.com/x",
        "https://example.com/x\r\nX-Evil: 1", "https://example.com/x\nX-Evil: 1", "https://exa mple.com", "https://example.com/(x)", "",
    ])
    def test_an_unusable_url_falls_back_to_the_default(self, monkeypatch, bad):
        monkeypatch.setenv("NG_CALLS_USER_AGENT_URL", bad)
        agent = http_identity.user_agent()
        assert agent.endswith(f"(+{DEFAULT_URL})")
        assert FORMAT.match(agent)

    def test_a_corrected_value_is_logged_once(self, monkeypatch, caplog):
        monkeypatch.setenv("NG_CALLS_USER_AGENT_URL", "not a url")
        with caplog.at_level("WARNING"):
            http_identity.user_agent()
            http_identity.user_agent()
        assert len([r for r in caplog.records if "NG_CALLS_USER_AGENT_URL" in r.getMessage()]) == 1

    def test_it_carries_nothing_about_the_machine_or_the_person(self):
        agent = http_identity.user_agent().lower()
        for private in (socket.gethostname(), os.path.expanduser("~"), os.environ.get("USER", ""), os.environ.get("HOME", "")):
            if len(private) > 3:
                assert private.lower() not in agent

    def test_the_version_matches_the_app_version(self):
        package_file = pathlib.Path(__file__).parents[4] / "frontend" / "package.json"
        if not package_file.exists():
            pytest.skip("needs a full checkout: frontend/package.json is not in the backend container")
        package = json.loads(package_file.read_text())
        assert http_identity.APP_VERSION == package["version"], (
            "services/http_identity.py APP_VERSION must equal the version in frontend/package.json; "
            "change both together when the version changes"
        )

    def test_the_api_reports_the_same_version(self):
        from main import app

        assert app.version == http_identity.APP_VERSION


class TestRoutesThatNeedTheirOwnString:
    def test_nintendo_keeps_the_official_apps_string(self):
        from services import nintendo

        agent = nintendo._MOON_HEADERS["User-Agent"]
        assert agent is not None and agent.startswith("moon_ANDROID/")
        assert "NextGame" not in agent

    def test_the_other_nintendo_sign_in_strings_are_unchanged(self):
        source = pathlib.Path(__file__).parents[3].joinpath("services", "nintendo.py").read_text()
        assert '"NASDKAPI; Android"' in source
        assert '"Dalvik/2.1.0 (Linux; U; Android 8.0.0)"' in source
        assert "http_identity.headers" not in source and "import http_identity" not in source


@pytest.mark.asyncio
class TestClientsSendIt:
    @respx.mock
    async def test_igdb_queries(self):
        from api import igdb

        route = respx.post(f"{igdb.IGDB_API_BASE}/games").mock(return_value=httpx.Response(200, json=[]))
        with patch("api.igdb.acquire_async", new=AsyncMock()), patch("api.igdb.get_igdb_token", new=AsyncMock(return_value="t")):
            await igdb.igdb_query("games", "fields id;")
        assert route.calls.last.request.headers["user-agent"] == http_identity.user_agent()

    @respx.mock
    async def test_the_igdb_token_request(self):
        from api import igdb

        route = respx.post(igdb.IGDB_TOKEN_URL).mock(
            return_value=httpx.Response(200, json={"access_token": "x", "expires_in": 3600}))
        igdb._token_cache.update({"token": None, "expires_at": 0})
        await igdb.get_igdb_token()
        assert route.calls.last.request.headers["user-agent"] == http_identity.user_agent()

    @respx.mock
    async def test_steam_web_requests_on_a_shared_client(self):
        from api import steam

        route = respx.get("https://api.steampowered.com/x").mock(return_value=httpx.Response(200, json={}))
        async with httpx.AsyncClient() as shared:
            with patch("api.steam.acquire_async", new=AsyncMock()):
                await steam._steam_get("https://api.steampowered.com/x", {}, client=shared)
        assert route.calls.last.request.headers["user-agent"] == http_identity.user_agent()

    @respx.mock
    async def test_steam_web_requests_on_their_own_client(self):
        from api import steam

        route = respx.get("https://api.steampowered.com/x").mock(return_value=httpx.Response(200, json={}))
        with patch("api.steam.acquire_async", new=AsyncMock()):
            await steam._steam_get("https://api.steampowered.com/x", {})
        assert route.calls.last.request.headers["user-agent"] == http_identity.user_agent()

    @respx.mock
    def test_the_playstation_plus_catalogue_call(self):
        from services import ps_plus_sync

        route = respx.get(url__regex=r"https://web\.np\.playstation\.com/api/graphql/v1/op.*").mock(
            return_value=httpx.Response(200, json={"data": {"purchasedTitlesRetrieve": {"games": [], "pageInfo": {"isLast": True}}}}))
        with patch("services.ps_plus_sync.psn_rate_limit.before_request", return_value=MagicMock()), \
                patch("services.ps_plus_sync.psn_rate_limit.record"), patch("services.ps_plus_sync.call_guard.end_call"):
            ps_plus_sync._fetch_page("token", 0)
        assert route.calls.last.request.headers["user-agent"] == http_identity.user_agent()
        assert route.calls.last.request.headers["authorization"] == "Bearer token"

    @respx.mock
    def test_storefront_and_steamspy_lookups(self):
        from services import game_features

        spy = respx.get("https://steamspy.com/api.php").mock(return_value=httpx.Response(200, json={}))
        store = respx.get("https://store.steampowered.com/api/appdetails").mock(
            return_value=httpx.Response(200, json={"1": {"success": False}}))
        game_features.extract_steam_tags(1)
        game_features.fetch_steam_appdetails(1)
        assert spy.calls.last.request.headers["user-agent"] == http_identity.user_agent()
        assert store.calls.last.request.headers["user-agent"] == http_identity.user_agent()

    @respx.mock
    async def test_review_pages(self):
        from services import steam_reviews

        route = respx.get(steam_reviews._STEAM_REVIEWS_URL).mock(
            return_value=httpx.Response(200, json={"response": {"reviews": [], "cursor": "*"}}))
        with patch("services.store_calls.acquire_async", new=AsyncMock()):
            await steam_reviews.fetch_reviews(570)
        assert route.calls.last.request.headers["user-agent"] == http_identity.user_agent()

    async def test_xbox_requests(self):
        from services import call_policy, xbox

        seen = {}

        async def original(method, url, **kwargs):
            seen.update(kwargs["headers"])
            return SimpleNamespace(status_code=200, headers={})

        async def pass_through(_url, _budget, request, **_hooks):
            return await request()

        client = SimpleNamespace(session=SimpleNamespace(request=original))
        xbox.guard_session(client, call_policy.CallBudget(None, "xbox"), None)
        with patch("services.xbox.call_guard.guarded_call_async", new=pass_through):
            await client.session.request("GET", "https://example.test/x", headers={"Authorization": "XBL3.0 x"})
        assert seen["User-Agent"] == http_identity.user_agent()
        assert seen["Authorization"] == "XBL3.0 x"

    async def test_howlongtobeat_searches(self):
        import sys
        import types

        from api import hltb

        # The test setup replaces the library with a stub that has no request module.
        requests_module = types.ModuleType("howlongtobeatpy.HTMLRequests")
        requests_module.HTMLRequests = SimpleNamespace(USER_AGENT="library default")
        library = MagicMock()
        library.return_value.async_search = AsyncMock(return_value=[])
        with patch("howlongtobeatpy.HowLongToBeat", library), \
                patch("api.hltb.acquire_async", new=AsyncMock()), \
                patch.dict(sys.modules, {"howlongtobeatpy.HTMLRequests": requests_module}):
            await hltb.fetch_hltb_times("Hades")
        assert requests_module.HTMLRequests.USER_AGENT == http_identity.user_agent()

    async def test_a_library_without_the_request_module_keeps_working(self):
        from api import hltb

        library = MagicMock()
        library.return_value.async_search = AsyncMock(return_value=[])
        with patch("howlongtobeatpy.HowLongToBeat", library), patch("api.hltb.acquire_async", new=AsyncMock()):
            assert await hltb.fetch_hltb_times("Hades") is None
