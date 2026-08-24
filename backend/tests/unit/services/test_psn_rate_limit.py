"""
The PSN request budget.

PSNAWP throttles its own requests, but names its own tracking file with the
current process id and a timestamp — every fresh client resets that counter to
zero, which is exactly what a Celery task does on every run. This module is
what actually enforces a budget across separate task executions, backed by
Redis rather than PSNAWP's own per-process state.

Uses a small in-memory fake of the sorted-set operations rather than a real
Redis connection — deterministic, and these tests never need Redis or PSN to
actually be reachable to prove the budget math is right.
"""
import pytest

from services import psn_rate_limit as rl


class FakeSortedSet:
    """Just enough of Redis's ZADD/ZREMRANGEBYSCORE/ZCARD/ZRANGE to test against."""

    def __init__(self):
        self._entries: dict[str, float] = {}

    def zadd(self, key, mapping):
        self._entries.update(mapping)

    def zremrangebyscore(self, key, min_score, max_score):
        removed = [m for m, s in self._entries.items() if min_score <= s <= max_score]
        for m in removed:
            del self._entries[m]
        return len(removed)

    def zcard(self, key):
        return len(self._entries)

    def zrange(self, key, start, stop, withscores=False):
        ordered = sorted(self._entries.items(), key=lambda kv: kv[1])
        window = ordered[start: stop + 1] if stop != -1 else ordered[start:]
        return window if withscores else [m for m, _ in window]


@pytest.fixture
def fake_redis(monkeypatch):
    store = FakeSortedSet()
    monkeypatch.setattr(rl, "_client", lambda redis_url: store)
    return store


class TestBudgetEnforcement:
    def test_passes_on_an_empty_ledger(self, fake_redis):
        rl.enforce_budget("redis://fake", 5, ceiling=10)  # must not raise

    def test_refuses_once_the_ceiling_would_be_crossed(self, fake_redis):
        rl.record("redis://fake", 8)

        with pytest.raises(rl.PSNRateLimitExceeded):
            rl.enforce_budget("redis://fake", 3, ceiling=10)  # 8 + 3 = 11 > 10

    def test_exactly_at_the_ceiling_is_allowed(self, fake_redis):
        rl.record("redis://fake", 8)

        rl.enforce_budget("redis://fake", 2, ceiling=10)  # 8 + 2 = 10, not over

    def test_the_refusal_names_a_wait_time(self, fake_redis):
        rl.record("redis://fake", 10)

        with pytest.raises(rl.PSNRateLimitExceeded, match=r"\d+ requests already made"):
            rl.enforce_budget("redis://fake", 1, ceiling=10)


class TestWindowExpiry:
    def test_old_entries_do_not_count(self, fake_redis, monkeypatch):
        import time

        old = time.time() - rl.WINDOW_SECONDS - 60
        fake_redis._entries["stale"] = old

        assert rl.requests_in_window("redis://fake") == 0

    def test_recent_entries_do_count(self, fake_redis):
        rl.record("redis://fake", 5)

        assert rl.requests_in_window("redis://fake") == 5

    def test_a_mix_only_counts_the_recent_ones(self, fake_redis):
        import time

        fake_redis._entries["old"] = time.time() - rl.WINDOW_SECONDS - 1
        rl.record("redis://fake", 3)

        assert rl.requests_in_window("redis://fake") == 3


class TestFailsClosed:
    """No secondary account exists — an unreachable Redis must refuse, not skip."""

    def test_enforce_budget_refuses_when_redis_is_unreachable(self, monkeypatch):
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: None)

        with pytest.raises(rl.PSNRateLimitUnavailable):
            rl.enforce_budget("redis://unreachable", 1)

    def test_record_refuses_when_redis_is_unreachable(self, monkeypatch):
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: None)

        with pytest.raises(rl.PSNRateLimitUnavailable):
            rl.record("redis://unreachable", 1)

    def test_requests_in_window_refuses_when_redis_is_unreachable(self, monkeypatch):
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: None)

        with pytest.raises(rl.PSNRateLimitUnavailable):
            rl.requests_in_window("redis://unreachable")


class TestInstallHook:
    """
    Patches the real RequestBuilder class from the installed psnawp package —
    no network call happens anywhere in this class. `guarded()` raises before
    ever reaching `original()`, which is the whole point being tested.
    """

    @pytest.fixture(autouse=True)
    def _reset_patch(self):
        from psnawp_api.core.request_builder import RequestBuilder

        original = RequestBuilder.request
        yield
        RequestBuilder.request = original  # undo the patch so tests stay isolated

    def test_a_real_request_is_blocked_before_it_would_be_sent(self, fake_redis):
        from psnawp_api.core.request_builder import RequestBuilder

        rl.record("redis://fake", 100)  # already at the ceiling
        rl.install_hook("redis://fake", ceiling=100)

        fake_self = object.__new__(RequestBuilder)  # never calling __init__ — no real session needed
        with pytest.raises(rl.PSNRateLimitExceeded):
            RequestBuilder.request(fake_self, "GET", url="https://example.invalid")

    def test_installing_twice_does_not_double_patch(self, fake_redis):
        from psnawp_api.core.request_builder import RequestBuilder

        rl.install_hook("redis://fake", ceiling=100)
        once_wrapped = RequestBuilder.request
        rl.install_hook("redis://fake", ceiling=100)

        assert RequestBuilder.request is once_wrapped
