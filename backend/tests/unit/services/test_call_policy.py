"""
The shared outbound-call policy: day and sync counts, caps, pauses and limits
read from the environment (specs/platform-call-safety.md).

Against `fakeredis`, like the token-bucket tests, with the clock passed in so
nothing sleeps.
"""
import logging

import pytest

pytest.importorskip("lupa")
import fakeredis  # noqa: E402

from services import call_policy as cp  # noqa: E402
from services import rate_limiter as rl  # noqa: E402

DAY = 86_400
# 2026-12-26 12:00:00 UTC
NOON = 1_798_286_400.0


@pytest.fixture
def fake_client(monkeypatch):
    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    monkeypatch.setattr(cp, "safe_redis_from_url", wire)
    monkeypatch.setattr(rl, "safe_redis_from_url", wire)
    return client


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for service in cp.SERVICES:
        for field in ("GAP_SECONDS", "SYNC_CAP", "DAY_CAP"):
            monkeypatch.delenv(f"NG_CALLS_{service.upper()}_{field}", raising=False)
    cp._warned.clear()
    cp._registered_gaps.clear()
    rl._local_last_acquire.clear()
    yield
    cp._warned.clear()


URL = "redis://fake"


class TestLimitsFromTheEnvironment:
    def test_the_defaults_are_the_conservative_ones(self):
        xbox = cp.limits_for("xbox")
        assert (xbox.gap_seconds, xbox.sync_cap, xbox.day_cap) == (3.0, 300, 600)
        assert cp.limits_for("psn").day_cap == 200
        assert cp.limits_for("nintendo").sync_cap == 40

    def test_every_default_sits_below_its_ceiling(self):
        for name, spec in cp.SERVICES.items():
            assert spec.sync_cap <= spec.sync_ceiling, name
            assert spec.day_cap <= spec.day_ceiling, name

    def test_a_cap_can_be_lowered(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_XBOX_DAY_CAP", "100")
        assert cp.limits_for("xbox").day_cap == 100

    def test_a_cap_can_be_raised_up_to_the_ceiling(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_XBOX_DAY_CAP", "900")
        assert cp.limits_for("xbox").day_cap == 900

    def test_a_cap_above_the_ceiling_is_clamped_and_warned_about(self, monkeypatch, caplog):
        monkeypatch.setenv("NG_CALLS_XBOX_DAY_CAP", "999999")
        with caplog.at_level(logging.WARNING):
            limits = cp.limits_for("xbox")
        assert limits.day_cap == cp.SERVICES["xbox"].day_ceiling
        assert "NG_CALLS_XBOX_DAY_CAP" in caplog.text

    def test_the_warning_is_logged_once_per_setting(self, monkeypatch, caplog):
        monkeypatch.setenv("NG_CALLS_XBOX_DAY_CAP", "999999")
        with caplog.at_level(logging.WARNING):
            cp.limits_for("xbox")
            cp.limits_for("xbox")
        assert caplog.text.count("NG_CALLS_XBOX_DAY_CAP") == 1

    def test_a_gap_can_be_made_slower_but_never_faster(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_XBOX_GAP_SECONDS", "6")
        assert cp.limits_for("xbox").gap_seconds == 6.0
        monkeypatch.setenv("NG_CALLS_XBOX_GAP_SECONDS", "0.1")
        assert cp.limits_for("xbox").gap_seconds == 3.0

    @pytest.mark.parametrize("bad", ["", "abc", "-5", "0", "nan"])
    def test_an_unusable_value_falls_back_to_the_default(self, monkeypatch, bad):
        monkeypatch.setenv("NG_CALLS_XBOX_DAY_CAP", bad)
        assert cp.limits_for("xbox").day_cap == 600

    def test_an_unknown_service_is_an_error(self):
        with pytest.raises(cp.UnknownService):
            cp.limits_for("playstation_store")


class TestStartupCheck:
    def test_it_warns_about_every_setting_that_had_to_be_corrected(self, monkeypatch, caplog):
        monkeypatch.setenv("NG_CALLS_XBOX_DAY_CAP", "999999")
        monkeypatch.setenv("NG_CALLS_PSN_GAP_SECONDS", "0.1")
        with caplog.at_level(logging.WARNING):
            cp.check_settings()
        assert "NG_CALLS_XBOX_DAY_CAP" in caplog.text
        assert "NG_CALLS_PSN_GAP_SECONDS" in caplog.text

    def test_it_is_quiet_when_nothing_is_set(self, caplog):
        with caplog.at_level(logging.WARNING):
            cp.check_settings()
        assert caplog.text == ""


class TestDayCount:
    def test_a_call_is_counted_for_the_utc_day(self, fake_client):
        cp.record_call(URL, "xbox", now=NOON)
        cp.record_call(URL, "xbox", now=NOON + 5)
        assert cp.calls_today(URL, "xbox", now=NOON + 10) == 2

    def test_the_count_starts_again_at_utc_midnight(self, fake_client):
        cp.record_call(URL, "xbox", now=NOON)
        assert cp.calls_today(URL, "xbox", now=NOON + DAY) == 0

    def test_old_days_clean_themselves_up(self, fake_client):
        cp.record_call(URL, "xbox", now=NOON)
        keys = [k for k in fake_client.keys("calls:xbox:*")]
        assert keys and all(0 < fake_client.ttl(k) <= 3 * DAY for k in keys)

    def test_services_are_counted_separately(self, fake_client):
        cp.record_call(URL, "xbox", now=NOON)
        assert cp.calls_today(URL, "psn", now=NOON) == 0

    def test_the_count_is_unknown_when_redis_is_down(self):
        assert cp.calls_today("redis://invalid-redis:1/0", "xbox", now=NOON) is None


class TestCaps:
    def test_the_sync_cap_ends_the_run(self, fake_client, monkeypatch):
        monkeypatch.setenv("NG_CALLS_NINTENDO_SYNC_CAP", "3")
        budget = cp.CallBudget(URL, "nintendo")
        for _ in range(3):
            budget.before_call(now=NOON)
            budget.after_call(now=NOON)
        with pytest.raises(cp.CallBlocked) as blocked:
            budget.before_call(now=NOON)
        assert blocked.value.reason == cp.SYNC_CAP

    def test_a_new_run_gets_a_fresh_sync_allowance(self, fake_client, monkeypatch):
        monkeypatch.setenv("NG_CALLS_NINTENDO_SYNC_CAP", "1")
        first = cp.CallBudget(URL, "nintendo")
        first.before_call(now=NOON)
        first.after_call(now=NOON)
        second = cp.CallBudget(URL, "nintendo")
        second.before_call(now=NOON)  # does not raise

    def test_the_day_cap_stops_every_run_until_midnight(self, fake_client, monkeypatch):
        monkeypatch.setenv("NG_CALLS_NINTENDO_DAY_CAP", "2")
        for _ in range(2):
            cp.record_call(URL, "nintendo", now=NOON)
        with pytest.raises(cp.CallBlocked) as blocked:
            cp.CallBudget(URL, "nintendo").before_call(now=NOON)
        assert blocked.value.reason == cp.DAILY_CAP
        cp.CallBudget(URL, "nintendo").before_call(now=NOON + DAY)  # new UTC day

    def test_a_call_that_was_never_made_is_not_counted(self, fake_client):
        budget = cp.CallBudget(URL, "xbox")
        budget.before_call(now=NOON)
        assert cp.calls_today(URL, "xbox", now=NOON) == 0


class TestPause:
    def test_a_paused_service_refuses_calls_until_the_pause_ends(self, fake_client):
        cp.pause(URL, "xbox", 3600, now=NOON)
        with pytest.raises(cp.CallBlocked) as blocked:
            cp.CallBudget(URL, "xbox").before_call(now=NOON + 60)
        assert blocked.value.reason == cp.PAUSED
        assert blocked.value.until == NOON + 3600
        cp.CallBudget(URL, "xbox").before_call(now=NOON + 3601)

    def test_the_pause_expires_by_itself(self, fake_client):
        cp.pause(URL, "xbox", 3600, now=NOON)
        key = fake_client.keys("calls:xbox:pause")[0]
        assert 0 < fake_client.ttl(key) <= 3600

    def test_the_pause_is_shared_through_redis(self, fake_client):
        cp.pause(URL, "xbox", 600, now=NOON)
        assert cp.paused_until(URL, "xbox", now=NOON + 1) == NOON + 600
        assert cp.paused_until(URL, "psn", now=NOON + 1) is None

    def test_a_pause_never_shortens_a_longer_one(self, fake_client):
        cp.pause(URL, "xbox", 6 * 3600, now=NOON)
        cp.pause(URL, "xbox", 60, now=NOON)
        assert cp.paused_until(URL, "xbox", now=NOON) == NOON + 6 * 3600


class TestRedisDown:
    DOWN = "redis://invalid-redis:1/0"

    @pytest.mark.parametrize("service", ["xbox", "psn", "nintendo"])
    def test_account_routes_fail_closed(self, service):
        with pytest.raises(cp.CallBlocked) as blocked:
            cp.CallBudget(self.DOWN, service).before_call(now=NOON)
        assert blocked.value.reason == cp.REDIS_UNAVAILABLE

    @pytest.mark.parametrize("service", ["igdb", "hltb", "steam_web", "steam_store", "steamspy"])
    def test_metadata_services_keep_working_with_the_sync_cap_only(self, service, monkeypatch):
        monkeypatch.setenv(f"NG_CALLS_{service.upper()}_SYNC_CAP", "2")
        budget = cp.CallBudget(self.DOWN, service)
        for _ in range(2):
            budget.before_call(now=NOON)
            budget.after_call(now=NOON)
        with pytest.raises(cp.CallBlocked) as blocked:
            budget.before_call(now=NOON)
        assert blocked.value.reason == cp.SYNC_CAP


class _BrokenRedis:
    """A client that exists but whose server is gone, as in a real outage."""

    def _fail(self, *args, **kwargs):
        import redis

        raise redis.ConnectionError("connection refused")

    get = hget = eval = set = delete = pipeline = _fail


@pytest.fixture
def broken_redis(monkeypatch):
    monkeypatch.setattr(cp, "safe_redis_from_url", lambda url: _BrokenRedis())


class TestRealRedisOutage:
    @pytest.mark.parametrize("service", ["xbox", "psn", "nintendo"])
    def test_account_routes_stop_with_a_typed_reason(self, broken_redis, service):
        with pytest.raises(cp.CallBlocked) as blocked:
            cp.CallBudget(URL, service).before_call(now=NOON)
        assert blocked.value.reason == cp.REDIS_UNAVAILABLE

    @pytest.mark.parametrize("service", ["igdb", "hltb", "steam_web", "steam_store", "steamspy"])
    def test_metadata_services_carry_on_under_the_sync_cap(self, broken_redis, service, monkeypatch):
        monkeypatch.setenv(f"NG_CALLS_{service.upper()}_SYNC_CAP", "2")
        budget = cp.CallBudget(URL, service)
        for _ in range(2):
            budget.before_call(now=NOON)
            budget.after_call(now=NOON)  # must not raise: the request already went out
        with pytest.raises(cp.CallBlocked) as blocked:
            budget.before_call(now=NOON)
        assert blocked.value.reason == cp.SYNC_CAP

    def test_counting_pausing_and_reading_never_raise(self, broken_redis):
        cp.record_call(URL, "xbox", now=NOON)
        cp.pause(URL, "xbox", 60, now=NOON)
        cp.set_pause_level(URL, "xbox", 2)
        assert cp.calls_today(URL, "xbox", now=NOON) is None
        assert cp.paused_until(URL, "xbox", now=NOON) is None
        assert cp.pause_level(URL, "xbox") == 0
        assert all(row["calls_today"] is None for row in cp.usage(URL, now=NOON))


class TestStoredStateEdges:
    def test_an_unreadable_pause_stops_an_account_route_but_not_metadata(self, fake_client):
        fake_client.hset("calls:xbox:pause", "until", "garbage")
        fake_client.hset("calls:igdb:pause", "until", "garbage")
        with pytest.raises(cp.CallBlocked) as blocked:
            cp.CallBudget(URL, "xbox").before_call(now=NOON)
        assert blocked.value.reason == cp.REDIS_UNAVAILABLE
        cp.CallBudget(URL, "igdb").before_call(now=NOON)
        assert cp.paused_until(URL, "xbox", now=NOON) is None

    @pytest.mark.parametrize("seconds", [0, -5])
    def test_a_pause_of_nothing_stores_nothing(self, fake_client, seconds):
        cp.pause(URL, "xbox", seconds, now=NOON)
        assert fake_client.keys("calls:xbox:pause") == []

    def test_the_pause_level_is_stored_and_cleared(self, fake_client):
        assert cp.pause_level(URL, "xbox") == 0
        cp.set_pause_level(URL, "xbox", 2)
        assert cp.pause_level(URL, "xbox") == 2
        assert 0 < fake_client.ttl("calls:xbox:pause_level") <= 3 * DAY
        cp.set_pause_level(URL, "xbox", 0)
        assert cp.pause_level(URL, "xbox") == 0

    def test_a_day_boundary_inside_one_run_starts_a_fresh_day_count(self, fake_client, monkeypatch):
        monkeypatch.setenv("NG_CALLS_NINTENDO_DAY_CAP", "1")
        budget = cp.CallBudget(URL, "nintendo")
        budget.before_call(now=NOON)
        budget.after_call(now=NOON)
        with pytest.raises(cp.CallBlocked):
            cp.CallBudget(URL, "nintendo").before_call(now=NOON + 60)
        cp.CallBudget(URL, "nintendo").before_call(now=NOON + DAY)  # a new UTC day


class TestGapBetweenCalls:
    def test_two_back_to_back_xbox_calls_are_a_full_gap_apart(self, fake_client, monkeypatch):
        now = {"t": NOON}
        monkeypatch.setattr(rl.time, "time", lambda: now["t"])
        assert cp.try_gap(URL, "xbox") == 0.0
        wait = cp.try_gap(URL, "xbox")
        assert wait == pytest.approx(3.0, abs=0.05)
        now["t"] += 3.0
        assert cp.try_gap(URL, "xbox") == 0.0

    def test_a_slower_gap_setting_widens_the_wait(self, fake_client, monkeypatch):
        monkeypatch.setenv("NG_CALLS_XBOX_GAP_SECONDS", "6")
        now = {"t": NOON}
        monkeypatch.setattr(rl.time, "time", lambda: now["t"])
        cp.try_gap(URL, "xbox")
        assert cp.try_gap(URL, "xbox") == pytest.approx(6.0, abs=0.05)

    def test_the_bucket_is_built_once_per_gap_value(self, fake_client):
        cp.try_gap(URL, "xbox")
        first = rl.BUCKETS["calls_xbox"]
        cp.try_gap(URL, "xbox")
        assert rl.BUCKETS["calls_xbox"] is first

    def test_a_service_with_its_own_bucket_keeps_it(self):
        with pytest.raises(cp.UnknownService):
            cp.try_gap(URL, "igdb")


class TestUsage:
    def test_it_lists_every_service_with_count_cap_and_state(self, fake_client):
        cp.record_call(URL, "xbox", now=NOON)
        cp.pause(URL, "psn", 600, now=NOON)
        rows = {row["service"]: row for row in cp.usage(URL, now=NOON + 1)}
        assert set(rows) == set(cp.SERVICES)
        assert rows["xbox"] == {"service": "xbox", "calls_today": 1, "day_cap": 600, "state": "ok", "paused_until": None}
        assert rows["psn"]["state"] == "paused"
        assert rows["psn"]["paused_until"] == NOON + 600

    def test_a_service_near_its_cap_reads_as_slowed(self, fake_client, monkeypatch):
        monkeypatch.setenv("NG_CALLS_NINTENDO_DAY_CAP", "10")
        for _ in range(9):
            cp.record_call(URL, "nintendo", now=NOON)
        row = {r["service"]: r for r in cp.usage(URL, now=NOON)}["nintendo"]
        assert row["state"] == "slowed"

    def test_the_count_reads_none_when_redis_is_down(self):
        rows = cp.usage("redis://invalid-redis:1/0", now=NOON)
        assert all(row["calls_today"] is None for row in rows)
