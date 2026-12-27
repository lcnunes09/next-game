"""
IGDB requests under the shared call rules (specs/platform-call-safety.md).

Every IGDB request passes through `api.igdb.igdb_query`. These tests check what the
shared rules add there: a slow-down is waited out and retried, a server error is never
read as "no matches", and the per-run and per-day caps hold the service back.
"""
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from api.igdb import IGDB_API_BASE, IgdbUnavailable, igdb_query
from services import call_policy, rate_limiter

URL = f"{IGDB_API_BASE}/games"
ROWS = [{"id": 1, "name": "Phantasy Star"}]


@pytest.fixture(autouse=True)
def _wired(monkeypatch):
    pytest.importorskip("lupa")
    import fakeredis
    from services import call_guard

    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    for module in (call_policy, call_guard, rate_limiter):
        monkeypatch.setattr(module, "safe_redis_from_url", wire)
    monkeypatch.setattr("api.igdb.settings.redis_url", "redis://fake", raising=False)
    call_policy._warned.clear()
    for field in ("SYNC_CAP", "DAY_CAP"):
        monkeypatch.delenv(f"NG_CALLS_IGDB_{field}", raising=False)
    with (
        patch("api.igdb.acquire_async", new=AsyncMock()),
        patch("api.igdb.get_igdb_token", new=AsyncMock(return_value="t")),
        patch("api.igdb._sleep", new=AsyncMock()) as slept,
    ):
        yield slept


pytestmark = pytest.mark.asyncio


class TestSlowDowns:
    @respx.mock
    async def test_a_slow_down_is_waited_out_and_retried(self, _wired):
        route = respx.post(URL).mock(side_effect=[
            httpx.Response(429, headers={"Retry-After": "4"}),
            httpx.Response(200, json=ROWS),
        ])
        assert await igdb_query("games", "fields id;") == ROWS
        assert route.call_count == 2
        assert _wired.await_args_list[0].args[0] >= 4

    @respx.mock
    async def test_a_server_error_is_not_read_as_no_matches(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")  # fewer than the streak that starts a rest
        respx.post(URL).mock(return_value=httpx.Response(500))
        with pytest.raises(IgdbUnavailable):
            await igdb_query("games", "fields id;")

    @respx.mock
    async def test_a_persistent_server_error_with_the_default_attempts_rests_the_service(self):
        route = respx.post(URL).mock(return_value=httpx.Response(500))
        with pytest.raises(call_policy.HeldBack) as held:
            await igdb_query("games", "fields id;")
        assert held.value.reason == call_policy.PAUSED
        assert route.call_count == 3
        assert call_policy.paused_until("redis://fake", "igdb") is not None

    @respx.mock
    async def test_a_person_waiting_gets_one_attempt(self):
        route = respx.post(URL).mock(return_value=httpx.Response(500))
        with pytest.raises(IgdbUnavailable):
            await igdb_query("games", "fields id;", lane=rate_limiter.Lane.INTERACTIVE)
        assert route.call_count == 1

    @respx.mock
    async def test_a_missing_game_is_an_answer(self):
        route = respx.post(URL).mock(return_value=httpx.Response(404))
        assert await igdb_query("games", "fields id;") == []
        assert route.call_count == 1

    @respx.mock
    async def test_repeated_slow_downs_rest_the_service(self):
        respx.post(URL).mock(return_value=httpx.Response(429))
        with pytest.raises(rate_limiter.RateLimitTimeout):
            await igdb_query("games", "fields id;")
        assert call_policy.paused_until("redis://fake", "igdb") is not None


class TestCaps:
    @respx.mock
    async def test_calls_are_counted_for_the_day(self):
        respx.post(URL).mock(return_value=httpx.Response(200, json=ROWS))
        for _ in range(3):
            await igdb_query("games", "fields id;")
        assert call_policy.calls_today("redis://fake", "igdb") == 3

    @respx.mock
    async def test_the_run_cap_holds_the_service_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_IGDB_SYNC_CAP", "2")
        route = respx.post(URL).mock(return_value=httpx.Response(200, json=ROWS))
        with call_policy.metadata_run():
            await igdb_query("games", "fields id;")
            await igdb_query("games", "fields id;")
            with pytest.raises(call_policy.HeldBack) as held:
                await igdb_query("games", "fields id;")
        assert held.value.reason == call_policy.SYNC_CAP
        assert route.call_count == 2

    @respx.mock
    async def test_outside_a_run_each_call_has_its_own_run_cap(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_IGDB_SYNC_CAP", "1")
        route = respx.post(URL).mock(return_value=httpx.Response(200, json=ROWS))
        await igdb_query("games", "fields id;")
        await igdb_query("games", "fields id;")
        assert route.call_count == 2

    @respx.mock
    async def test_the_day_cap_holds_the_service_back(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_IGDB_DAY_CAP", "2")
        route = respx.post(URL).mock(return_value=httpx.Response(200, json=ROWS))
        await igdb_query("games", "fields id;")
        await igdb_query("games", "fields id;")
        with pytest.raises(call_policy.HeldBack) as held:
            await igdb_query("games", "fields id;")
        assert held.value.reason == call_policy.DAILY_CAP
        assert route.call_count == 2

    @respx.mock
    async def test_a_held_back_strict_call_is_not_reported_as_an_outage(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_IGDB_DAY_CAP", "1")
        respx.post(URL).mock(return_value=httpx.Response(200, json=ROWS))
        await igdb_query("games", "fields id;")
        with pytest.raises(rate_limiter.RateLimitTimeout):
            await igdb_query("games", "fields id;", strict=True)


class TestTokenRefresh:
    @respx.mock
    async def test_a_revoked_token_is_replaced_once(self):
        from api.igdb import _token_cache

        route = respx.post(URL).mock(side_effect=[httpx.Response(401), httpx.Response(200, json=ROWS)])
        _token_cache.update({"token": "stale", "expires_at": 9e12})
        assert await igdb_query("games", "fields id;") == ROWS
        assert route.call_count == 2


BULK_TASKS = [
    "enrich_igdb_task", "refresh_stale_igdb_metadata_task", "recheck_unmatched_task",
    "ingest_catalog_task", "ingest_new_releases_task", "ingest_upcoming_releases_task",
    "ingest_master_database_task",
]


def _task_function(name):
    """The task's source, read from the file: the test setup replaces Celery with a stub, so
    the decorated task cannot be called here."""
    import ast
    import pathlib

    tree = ast.parse((pathlib.Path(__file__).parents[3] / "tasks" / "sync_tasks.py").read_text())
    return next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)


class TestBulkRuns:
    @pytest.mark.parametrize("name", BULK_TASKS)
    def test_each_bulk_task_runs_inside_one_allowance(self, name):
        import ast

        decorators = [ast.unparse(d) for d in _task_function(name).decorator_list]
        assert "call_policy.in_metadata_run" in decorators, f"{name} lost its @call_policy.in_metadata_run"

    def test_a_bulk_task_shares_one_allowance_and_a_plain_call_does_not(self):
        seen = []

        @call_policy.in_metadata_run
        def task():
            seen.append(call_policy.run_budget("redis://fake", "igdb"))
            seen.append(call_policy.run_budget("redis://fake", "igdb"))

        task()
        assert seen[0] is seen[1]
        assert call_policy.run_budget("redis://fake", "igdb") is not call_policy.run_budget("redis://fake", "igdb")

    def test_enrichment_stops_on_a_held_back_call_and_stamps_nothing(self, db, monkeypatch):
        import api.igdb
        from tasks.sync_tasks import enrich_pending_games
        from tests.conftest import make_game

        games = [make_game(db, name=f"Game {i}", steam_appid=None, igdb_enriched_at=None) for i in range(3)]
        asked = []

        async def held(game, _db):
            asked.append(game.name)
            raise call_policy.HeldBack(call_policy.CallBlocked("igdb", call_policy.DAILY_CAP))

        monkeypatch.setattr(api.igdb, "enrich_game", held)
        enrich_pending_games(db)
        assert len(asked) == 1  # the rest would be held back too
        for game in games:
            db.refresh(game)
            assert game.igdb_attempts == 0 and game.igdb_last_error is None

    @pytest.mark.parametrize("name", [
        "ingest_catalog_task", "ingest_new_releases_task", "ingest_upcoming_releases_task",
        "ingest_master_database_task",
    ])
    def test_an_ingest_that_is_held_back_ends_without_retrying(self, name):
        import ast

        handlers = [
            ast.unparse(h.type)
            for node in ast.walk(_task_function(name)) if isinstance(node, ast.Try)
            for h in node.handlers if h.type is not None
        ]
        assert handlers.index("call_policy.HeldBack") < handlers.index("Exception")
