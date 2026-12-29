"""GET /api/platforms/call-usage: today's outbound calls per service, for the Settings line.

Counts, caps and fixed state words only (specs/platform-call-safety.md, Phase 7).
"""
import pytest
from httpx import AsyncClient

from api import platforms as api_platforms
from services import call_policy
from tests.conftest import make_user

pytest.importorskip("lupa")


@pytest.fixture
def fake_redis(monkeypatch):
    import fakeredis

    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    monkeypatch.setattr(call_policy, "safe_redis_from_url", lambda url: client if url else None)
    monkeypatch.setattr(api_platforms.settings, "redis_url", "redis://fake", raising=False)
    return client


@pytest.mark.asyncio
class TestCallUsageRoute:
    async def test_lists_every_service_with_its_count_cap_and_state(self, client: AsyncClient, db, fake_redis):
        make_user(db)
        call_policy.record_call("redis://fake", "xbox")

        body = (await client.get("/api/platforms/call-usage")).json()

        rows = {r["service"]: r for r in body["services"]}
        assert set(rows) == set(call_policy.SERVICES)
        assert rows["xbox"]["calls_today"] == 1
        assert rows["xbox"]["day_cap"] == 600
        assert rows["xbox"]["state"] == "ok"
        assert rows["xbox"]["paused_until"] is None
        assert rows["xbox"]["label"]

    async def test_a_resting_service_reports_when_it_resumes(self, client: AsyncClient, db, fake_redis):
        make_user(db)
        call_policy.pause("redis://fake", "igdb", 3600)

        rows = {r["service"]: r for r in (await client.get("/api/platforms/call-usage")).json()["services"]}

        assert rows["igdb"]["state"] == "paused"
        assert rows["igdb"]["paused_until"].endswith("+00:00")

    async def test_an_unreadable_count_is_unknown_not_zero(self, client: AsyncClient, db, monkeypatch):
        make_user(db)
        monkeypatch.setattr(call_policy, "safe_redis_from_url", lambda url: None)

        rows = {r["service"]: r for r in (await client.get("/api/platforms/call-usage")).json()["services"]}

        assert rows["xbox"]["calls_today"] is None
        assert rows["xbox"]["state"] == "unknown"

    async def test_it_carries_nothing_personal(self, client: AsyncClient, db, fake_redis):
        make_user(db)
        text = (await client.get("/api/platforms/call-usage")).text.lower()
        for word in ("token", "gamertag", "bearer", "http"):
            assert word not in text

    async def test_it_is_not_taken_for_a_platform_name(self, client: AsyncClient, db, fake_redis):
        make_user(db)
        assert (await client.get("/api/platforms/call-usage")).status_code == 200
