"""
Steam store, SteamSpy and Steam review requests under the shared call rules
(specs/platform-call-safety.md).

Three hosts, two services: the store search, the app details and the reviews all draw on
`steam_store`; the community tags come from `steamspy`. A held-back or failing call must
never be stored as "nothing found".
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from services import call_policy, game_features, rate_limiter, steam_reviews
from services.rate_limiter import Lane

SPY = "https://steamspy.com/api.php"
SEARCH = "https://store.steampowered.com/api/storesearch"
DETAILS = "https://store.steampowered.com/api/appdetails"
REVIEWS = steam_reviews._STEAM_REVIEWS_URL


@pytest.fixture(autouse=True)
def _wired(monkeypatch):
    pytest.importorskip("lupa")
    import fakeredis
    from services import call_guard

    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    for module in (call_policy, call_guard, rate_limiter):
        monkeypatch.setattr(module, "safe_redis_from_url", wire)
    for module in (game_features, steam_reviews):
        monkeypatch.setattr(module.settings, "redis_url", "redis://fake", raising=False)
    call_policy._warned.clear()
    for service in ("STEAM_STORE", "STEAMSPY"):
        for field in ("SYNC_CAP", "DAY_CAP"):
            monkeypatch.delenv(f"NG_CALLS_{service}_{field}", raising=False)
    with (
        patch("services.store_calls._sleep") as slept,
        patch("services.store_calls._async_sleep", new=AsyncMock()) as slept_async,
        patch("services.store_calls.acquire_async", new=AsyncMock()),
    ):
        yield SimpleNamespace(sync=slept, asyn=slept_async)


def _today(service):
    return call_policy.calls_today("redis://fake", service)


class TestSteamSpyTags:
    @respx.mock
    def test_a_slow_down_is_waited_out_and_retried(self, _wired):
        route = respx.get(SPY).mock(side_effect=[
            httpx.Response(429, headers={"Retry-After": "3"}),
            httpx.Response(200, json={"tags": {"Roguelike": 10}}),
        ])
        assert game_features.extract_steam_tags(1) == ["Roguelike"]
        assert route.call_count == 2
        assert _wired.sync.call_args_list[0].args[0] >= 3
        assert _today("steamspy") == 2

    @respx.mock
    def test_a_server_error_is_not_read_as_no_tags(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")  # fewer than the streak that starts a rest
        respx.get(SPY).mock(return_value=httpx.Response(500))
        with pytest.raises(call_policy.HeldBack) as held:
            game_features.extract_steam_tags(1)
        assert held.value.reason == "failed"

    @respx.mock
    def test_a_dropped_connection_is_not_read_as_no_tags(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        respx.get(SPY).mock(side_effect=httpx.ConnectError("down"))
        with pytest.raises(call_policy.HeldBack):
            game_features.extract_steam_tags(1)

    @respx.mock
    def test_repeated_failures_rest_the_service(self):
        respx.get(SPY).mock(return_value=httpx.Response(500))
        with pytest.raises(call_policy.HeldBack) as held:
            game_features.extract_steam_tags(1)
        assert held.value.reason == call_policy.PAUSED
        assert call_policy.paused_until("redis://fake", "steamspy") is not None

    @respx.mock
    def test_a_missing_game_is_an_answer(self):
        route = respx.get(SPY).mock(return_value=httpx.Response(404))
        assert game_features.extract_steam_tags(1) is None
        assert route.call_count == 1

    @respx.mock
    @pytest.mark.parametrize("status", [400, 401, 403])
    def test_a_refusal_is_not_read_as_no_tags(self, status):
        route = respx.get(SPY).mock(return_value=httpx.Response(status))
        with pytest.raises(call_policy.HeldBack) as held:
            game_features.extract_steam_tags(1)
        assert held.value.reason == call_policy.FAILED
        assert route.call_count == 1

    @respx.mock
    def test_a_person_waiting_gets_one_attempt(self):
        route = respx.get(SPY).mock(return_value=httpx.Response(500))
        with pytest.raises(call_policy.HeldBack):
            game_features.extract_steam_tags(1, lane=Lane.INTERACTIVE)
        assert route.call_count == 1

    @respx.mock
    def test_the_run_cap_holds_the_service_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAMSPY_SYNC_CAP", "2")
        route = respx.get(SPY).mock(return_value=httpx.Response(200, json={"tags": {"A": 1}}))
        with call_policy.metadata_run():
            game_features.extract_steam_tags(1)
            game_features.extract_steam_tags(2)
            with pytest.raises(call_policy.HeldBack) as held:
                game_features.extract_steam_tags(3)
        assert held.value.reason == call_policy.SYNC_CAP
        assert route.call_count == 2

    @respx.mock
    def test_the_day_cap_holds_the_service_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAMSPY_DAY_CAP", "1")
        respx.get(SPY).mock(return_value=httpx.Response(200, json={"tags": {"A": 1}}))
        game_features.extract_steam_tags(1)
        with pytest.raises(call_policy.HeldBack) as held:
            game_features.extract_steam_tags(2)
        assert held.value.reason == call_policy.DAILY_CAP

    @respx.mock
    def test_a_game_stays_untagged_when_the_lookup_is_held_back(self, db, monkeypatch):
        from tests.conftest import make_game

        game = make_game(db, name="Hades", steam_appid=1145360, steam_tags=None)
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        respx.get(SPY).mock(return_value=httpx.Response(500))
        with pytest.raises(call_policy.HeldBack):
            game_features.enrich_game_features(game, db)
        db.refresh(game)
        assert game.steam_tags is None


class TestStoreCalls:
    @respx.mock
    def test_search_details_and_reviews_share_one_daily_count(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAM_STORE_DAY_CAP", "2")
        respx.get(SEARCH).mock(return_value=httpx.Response(200, json={"items": []}))
        respx.get(DETAILS).mock(return_value=httpx.Response(200, json={"1": {"success": False}}))
        game_features.resolve_steam_appid_by_name("Hades")
        game_features.fetch_steam_appdetails(1)
        assert _today("steam_store") == 2
        with pytest.raises(call_policy.HeldBack) as held:
            game_features.resolve_steam_appid_by_name("Hades II")
        assert held.value.reason == call_policy.DAILY_CAP

    @respx.mock
    def test_an_outage_on_appdetails_is_not_read_as_a_missing_game(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        respx.get(DETAILS).mock(return_value=httpx.Response(503))
        with pytest.raises(call_policy.HeldBack):
            game_features.fetch_steam_appdetails(1)

    @respx.mock
    def test_a_refusal_from_the_storefront_is_not_read_as_no_match(self):
        respx.get(SEARCH).mock(return_value=httpx.Response(403))
        with pytest.raises(call_policy.HeldBack):
            game_features.resolve_steam_appid_by_name("Hades")

    @respx.mock
    def test_an_outage_on_the_search_is_not_read_as_no_match(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        respx.get(SEARCH).mock(return_value=httpx.Response(503))
        with pytest.raises(call_policy.HeldBack):
            game_features.resolve_steam_appid_by_name("Hades")


@pytest.mark.asyncio
class TestReviews:
    def _page(self):
        return httpx.Response(200, json={"response": {"reviews": [], "cursor": "*"}})

    @respx.mock
    async def test_each_page_counts_as_a_call(self):
        respx.get(REVIEWS).mock(return_value=self._page())
        await steam_reviews.fetch_reviews(570)
        assert _today("steam_store") == 1

    @respx.mock
    async def test_a_slow_down_is_waited_out_and_retried(self, _wired):
        route = respx.get(REVIEWS).mock(side_effect=[httpx.Response(429), self._page()])
        assert await steam_reviews.fetch_reviews(570) == []
        assert route.call_count == 2
        assert _wired.asyn.await_count == 1

    @respx.mock
    async def test_a_slow_down_that_persists_is_held_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        respx.get(REVIEWS).mock(return_value=httpx.Response(429))
        with pytest.raises(call_policy.HeldBack) as held:
            await steam_reviews.fetch_reviews(570)
        assert held.value.reason == call_policy.THROTTLED

    @respx.mock
    async def test_a_server_error_is_a_failed_call_for_that_game(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        respx.get(REVIEWS).mock(return_value=httpx.Response(500))
        with pytest.raises(steam_reviews.SteamReviewsError):
            await steam_reviews.fetch_reviews(570)

    @respx.mock
    async def test_the_day_cap_holds_the_service_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAM_STORE_DAY_CAP", "1")
        respx.get(REVIEWS).mock(return_value=self._page())
        await steam_reviews.fetch_reviews(570)
        with pytest.raises(call_policy.HeldBack):
            await steam_reviews.fetch_reviews(571)


class TestBulkRuns:
    @pytest.mark.parametrize("name", ["enrich_steam_features_task", "enrich_reviews_task"])
    def test_each_steam_enrichment_task_runs_inside_one_allowance(self, name):
        from tests import task_source

        assert "call_policy.in_metadata_run" in task_source.decorators(name)

    @pytest.mark.parametrize("name", ["_pull_library_bg", "_expand_bg"])
    def test_each_dataset_pull_runs_inside_one_allowance(self, name):
        from tests import task_source

        assert "call_policy.in_metadata_run" in task_source.decorators(name, "api/dataset.py")


class TestHeldBackPulls:
    def test_a_held_back_library_pull_says_why_it_stopped(self, db):
        from api import dataset
        from tests.conftest import make_game

        game = make_game(db, steam_appid=570, name="Dota 2")
        held = call_policy.HeldBack(call_policy.CallBlocked("steam_store", call_policy.DAILY_CAP))
        dataset._pull_jobs["s1"] = {"status": "running", "total": 1, "done": 0, "errors": 0, "skipped": 0, "cancel": False}
        with patch("api.dataset.fetch_reviews", new=AsyncMock(side_effect=held)):
            dataset._pull_library_bg("s1", [(570, "Dota 2", game)])
        job = dataset._pull_jobs.pop("s1")
        assert job["status"] == "cancelled"
        assert "tomorrow" in job["stopped_reason"]

    def test_a_held_back_expand_says_why_it_stopped(self, db):
        from api import dataset

        held = call_policy.HeldBack(call_policy.CallBlocked("steam_store", call_policy.PAUSED))
        dataset._expand_job.update({"status": "running", "total": 1, "done": 0, "errors": 0})
        try:
            with patch("api.dataset._get_top_games_igdb", return_value=[(570, "Dota 2")]), \
                    patch("api.dataset.fetch_reviews", new=AsyncMock(side_effect=held)):
                dataset._expand_bg(1)
            assert dataset._expand_job["stopped_reason"].startswith("Steam asked to slow down")
        finally:
            dataset._expand_job.clear()
            dataset._expand_job["status"] = "idle"
