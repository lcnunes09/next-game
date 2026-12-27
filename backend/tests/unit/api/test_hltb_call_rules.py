"""
HowLongToBeat searches under the shared call rules (specs/platform-call-safety.md).

howlongtobeatpy loads the site's home page, its script and a token before each search,
so one search is counted as four calls (five by id, which first reads the game page).
The library hands back nothing when a request fails, which must never read as "not listed".
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.hltb import HltbUnavailable, HltbUrlError, apply_manual_hltb_match, fetch_hltb_times
from services import call_policy, rate_limiter
from tests import task_source

HIT = SimpleNamespace(
    game_name="Hades", similarity=1.0, main_story=22.0, main_extra=33.0, completionist=95.0,
    coop_time=None, mp_time=None,
)


@pytest.fixture(autouse=True)
def _wired(monkeypatch):
    pytest.importorskip("lupa")
    import fakeredis
    from services import call_guard

    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    for module in (call_policy, call_guard, rate_limiter):
        monkeypatch.setattr(module, "safe_redis_from_url", wire)
    monkeypatch.setattr("api.hltb.settings.redis_url", "redis://fake", raising=False)
    call_policy._warned.clear()
    for field in ("SYNC_CAP", "DAY_CAP"):
        monkeypatch.delenv(f"NG_CALLS_HLTB_{field}", raising=False)
    with patch("api.hltb.acquire_async", new=AsyncMock()), patch("api.hltb._sleep", new=AsyncMock()) as slept:
        yield slept


def _library(*answers):
    """A stand-in for howlongtobeatpy.HowLongToBeat whose searches give these answers in turn."""
    instance = MagicMock()
    instance.async_search = AsyncMock(side_effect=list(answers))
    return patch("howlongtobeatpy.HowLongToBeat", MagicMock(return_value=instance)), instance


def _today():
    return call_policy.calls_today("redis://fake", "hltb")


@pytest.mark.asyncio
class TestSearches:
    async def test_one_search_counts_as_the_four_requests_the_library_makes(self):
        patcher, _ = _library([HIT])
        with patcher:
            assert (await fetch_hltb_times("Hades"))["hltb_main"] == 22.0
        assert _today() == 4

    async def test_no_results_is_an_answer(self):
        patcher, library = _library([], [], [])
        with patcher:
            assert await fetch_hltb_times("Nothing Like It") is None
        assert library.async_search.await_count == 1  # an ordinary name has no fallback search
        assert _today() == 4

    async def test_a_failed_request_is_retried_after_a_wait(self, _wired):
        patcher, library = _library(None, [HIT])
        with patcher:
            assert (await fetch_hltb_times("Hades"))["hltb_main"] == 22.0
        assert library.async_search.await_count == 2
        assert _wired.await_count == 1
        assert _today() == 8

    async def test_a_search_that_keeps_failing_is_not_read_as_not_listed(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")  # fewer than the streak that starts a rest
        patcher, _ = _library(None, None)
        with patcher, pytest.raises(HltbUnavailable):
            await fetch_hltb_times("Hades")

    async def test_failures_with_the_default_attempts_rest_the_service(self):
        patcher, library = _library(None, None, None)
        with patcher, pytest.raises(call_policy.HeldBack) as held:
            await fetch_hltb_times("Hades")
        assert held.value.reason == call_policy.PAUSED
        assert call_policy.paused_until("redis://fake", "hltb") is not None

    async def test_a_person_waiting_gets_one_attempt(self):
        patcher, library = _library(None, [HIT])
        with patcher, pytest.raises(HltbUnavailable):
            await fetch_hltb_times("Hades", lane=rate_limiter.Lane.INTERACTIVE)
        assert library.async_search.await_count == 1


@pytest.mark.asyncio
class TestCaps:
    async def test_the_run_cap_holds_the_service_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_HLTB_SYNC_CAP", "4")
        patcher, library = _library([HIT], [HIT])
        with patcher, call_policy.metadata_run():
            await fetch_hltb_times("Hades")
            with pytest.raises(call_policy.HeldBack) as held:
                await fetch_hltb_times("Hades II")
        assert held.value.reason == call_policy.SYNC_CAP
        assert library.async_search.await_count == 1

    async def test_the_day_cap_holds_the_service_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_HLTB_DAY_CAP", "4")
        patcher, library = _library([HIT], [HIT])
        with patcher:
            await fetch_hltb_times("Hades")
            with pytest.raises(call_policy.HeldBack) as held:
                await fetch_hltb_times("Hades II")
        assert held.value.reason == call_policy.DAILY_CAP
        assert library.async_search.await_count == 1


@pytest.mark.asyncio
class TestManualMatch:
    async def test_a_pasted_link_counts_the_game_page_too(self, db):
        from tests.conftest import make_game

        game = make_game(db, name="Hades", steam_appid=None)
        instance = MagicMock()
        instance.async_search_from_id = AsyncMock(return_value=HIT)
        with patch("howlongtobeatpy.HowLongToBeat", MagicMock(return_value=instance)):
            await apply_manual_hltb_match(game, db, "https://howlongtobeat.com/game/62941")
        assert _today() == 5

    async def test_an_unknown_game_is_a_url_error_not_a_retry(self, db):
        from tests.conftest import make_game

        game = make_game(db, name="Hades", steam_appid=None)
        instance = MagicMock()
        instance.async_search_from_id = AsyncMock(return_value=None)
        with patch("howlongtobeatpy.HowLongToBeat", MagicMock(return_value=instance)):
            with pytest.raises(HltbUrlError):
                await apply_manual_hltb_match(game, db, "https://howlongtobeat.com/game/62941")
        assert instance.async_search_from_id.await_count == 1


class TestBulkRuns:
    @pytest.mark.parametrize("name", ["enrich_hltb_task", "recheck_unmatched_task"])
    def test_each_hltb_task_runs_inside_one_allowance(self, name):
        assert "call_policy.in_metadata_run" in task_source.decorators(name)


@pytest.mark.asyncio
class TestNothingIsStampedWhenTheSearchDoesNotHappen:
    async def test_a_held_back_search_leaves_the_game_alone(self, db, monkeypatch):
        from api.hltb import enrich_game_hltb
        from tests.conftest import make_game

        game = make_game(db, name="Hades", steam_appid=None, hltb_enriched_at=None, hltb_main=None)
        monkeypatch.setenv("NG_CALLS_HLTB_DAY_CAP", "4")
        for _ in range(4):
            call_policy.record_call("redis://fake", "hltb")
        patcher, library = _library([HIT])
        with patcher, pytest.raises(call_policy.HeldBack):
            await enrich_game_hltb(game, db)
        assert library.async_search.await_count == 0
        self._assert_untouched(db, game)

    async def test_a_search_that_keeps_failing_leaves_the_game_alone(self, db, monkeypatch):
        from api.hltb import enrich_game_hltb
        from tests.conftest import make_game

        game = make_game(db, name="Hades", steam_appid=None, hltb_enriched_at=None, hltb_main=None)
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        patcher, _ = _library(None, None)
        with patcher, pytest.raises(HltbUnavailable):
            await enrich_game_hltb(game, db)
        self._assert_untouched(db, game)

    @staticmethod
    def _assert_untouched(db, game):
        db.refresh(game)
        assert game.hltb_enriched_at is None
        assert game.hltb_main is None
        assert not game.hltb_listed_no_data
