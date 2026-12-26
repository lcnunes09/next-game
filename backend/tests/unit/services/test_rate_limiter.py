"""
The cross-process token-bucket rate limiter.

Against `fakeredis` with real Lua support (`lupa`) rather than a hand-rolled
fake sorted-set: the whole point of this module is a specific Lua script's
refill/consume/floor math, and a hand-transcribed Python fake would only
prove the transcription matches itself, not that the actual script run by
every real process is correct. Time is controlled explicitly (a fake clock
passed in place of `time.time()`) so tests are deterministic and don't sleep.
"""
import threading
import time

import pytest

pytest.importorskip("lupa")
import fakeredis  # noqa: E402

from services import rate_limiter as rl  # noqa: E402


@pytest.fixture
def fake_server():
    return fakeredis.FakeServer()


@pytest.fixture
def fake_client(fake_server, monkeypatch):
    """One fakeredis client wired in as `safe_redis_from_url`'s return value."""
    client = fakeredis.FakeStrictRedis(server=fake_server)
    monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: client if url else None)
    return client


@pytest.fixture(autouse=True)
def _reset_local_fallback_state():
    """The local-fallback dict is module-level — isolate tests from each other."""
    rl._local_last_acquire.clear()
    yield
    rl._local_last_acquire.clear()


@pytest.fixture
def clock(monkeypatch):
    """A controllable fake `time.time()`, advanced explicitly by each test."""
    state = {"now": 1_000_000.0}

    def fake_time():
        return state["now"]

    def advance(seconds):
        state["now"] += seconds

    monkeypatch.setattr(rl.time, "time", fake_time)
    advance.now = lambda: state["now"]
    return advance


# A bucket with easy numbers: 2 tokens/sec, capacity 4, reserve 1.
TEST_BUCKET = "igdb"


class TestBasics:
    def test_empty_bucket_starts_full(self, fake_client, clock):
        # First-ever acquire on a fresh key: capacity=4, cost=1 → succeeds instantly.
        wait = rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)
        assert wait == 0.0

    def test_refill_clamps_at_capacity(self, fake_client, clock):
        rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)  # 4 -> 3
        clock(1000)  # plenty of time to refill past capacity
        # Drain fully — if refill clamped correctly this is exactly `capacity` acquires.
        b = rl.BUCKETS[TEST_BUCKET]
        for _ in range(int(b.capacity)):
            assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) == 0.0
        # One more must fail — proves it didn't refill beyond capacity.
        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) > 0.0

    def test_unknown_bucket_raises(self, fake_client, clock):
        with pytest.raises(rl.UnknownBucket):
            rl.try_acquire("redis://fake", "not-a-real-bucket")


class TestLanesAndReserve:
    def test_background_refuses_below_reserve_while_interactive_can_still_drain(self, fake_client, clock):
        b = rl.BUCKETS[TEST_BUCKET]
        # Drain down to exactly the reserve using the background lane.
        drainable = int(b.capacity - b.reserve)
        for _ in range(drainable):
            assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.BACKGROUND) == 0.0

        # Background may not take the reserve.
        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.BACKGROUND) > 0.0

        # Interactive, on the same key, may still take it — it's allowed to
        # drain to zero.
        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) == 0.0

    def test_background_sustained_rate_is_not_slowed_by_the_reserve(self, fake_client, clock):
        """
        Load-bearing property of the whole design: the reserve limits burst
        size, not steady-state throughput. Draining one token at a time with
        exactly enough elapsed time between each (1/rate) must never be
        refused by BACKGROUND, however many times it's repeated — if the
        reserve leaked into a throughput cut this would eventually fail.
        """
        b = rl.BUCKETS[TEST_BUCKET]
        rl.reset("redis://fake", TEST_BUCKET)
        for _ in range(50):
            clock(1.0 / b.rate)
            assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.BACKGROUND) == 0.0


class TestCrossProcessSharing:
    def test_two_client_handles_share_one_budget(self, fake_server, monkeypatch, clock):
        """
        The actual bug this module fixes: two processes (here, two separate
        client handles against the same fakeredis server) draw down the same
        bucket, not independent ones — combined throughput is `rate`, not
        `2 * rate`.
        """
        client_a = fakeredis.FakeStrictRedis(server=fake_server)
        client_b = fakeredis.FakeStrictRedis(server=fake_server)
        clients = iter([client_a, client_b] * 10)
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: next(clients))

        b = rl.BUCKETS[TEST_BUCKET]
        successes = 0
        for _ in range(int(b.capacity)):
            if rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) == 0.0:
                successes += 1
        assert successes == int(b.capacity)

        # Bucket is now empty from the combined draw — a third handle sees
        # the same exhausted state, not a fresh independent bucket.
        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) > 0.0


class TestTimeoutAndBlocking:
    def test_acquire_with_timeout_zero_raises_immediately_if_empty(self, fake_client, clock):
        b = rl.BUCKETS[TEST_BUCKET]
        for _ in range(int(b.capacity)):
            rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)

        with pytest.raises(rl.RateLimitTimeout):
            rl.acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE, timeout=0)

    def test_acquire_with_timeout_zero_still_succeeds_if_a_token_is_available(self, fake_client, clock):
        rl.acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE, timeout=0)  # must not raise

    def test_acquire_blocks_then_succeeds_once_a_token_refills(self, fake_client, monkeypatch):
        """
        Real (short) sleeping, not the fake clock — proves `acquire()`'s
        sleep/retry loop actually waits out a real wait time rather than
        busy-looping on a rounded-to-zero wait (the truncation trap the
        Lua script's `tostring()` guards against).
        """
        b = rl.BUCKETS[TEST_BUCKET]
        for _ in range(int(b.capacity)):
            rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)

        start = time.monotonic()
        rl.acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE, timeout=5)
        elapsed = time.monotonic() - start
        # A token every 1/rate seconds; allow generous scheduling slack.
        assert 0 < elapsed < 3


class TestPenalize:
    def test_penalize_blocks_subsequent_background_acquires(self, fake_client, clock):
        rl.penalize("redis://fake", TEST_BUCKET, seconds=10)
        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.BACKGROUND) > 0.0

    def test_penalize_recovers_after_roughly_the_given_duration(self, fake_client, clock):
        rl.penalize("redis://fake", TEST_BUCKET, seconds=10)
        clock(10 + rl.BUCKETS[TEST_BUCKET].reserve + 1)  # past the penalty + floor
        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.BACKGROUND) == 0.0


class TestRedisUnavailableFallback:
    def test_falls_back_to_spaced_local_throttling_without_raising(self, monkeypatch, clock):
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: None)

        first = rl.try_acquire("redis://unreachable", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)
        assert first == 0.0
        # Immediately again, no elapsed time — must not run unthrottled.
        second = rl.try_acquire("redis://unreachable", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)
        assert second > 0.0

    def test_local_fallback_still_respects_spacing_after_enough_time_passes(self, monkeypatch, clock):
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: None)
        b = rl.BUCKETS[TEST_BUCKET]

        rl.try_acquire("redis://unreachable", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)
        clock(1.0 / b.rate)
        assert rl.try_acquire("redis://unreachable", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) == 0.0

    def test_penalize_is_a_noop_under_local_fallback(self, monkeypatch, clock):
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: None)
        rl.penalize("redis://unreachable", TEST_BUCKET, seconds=10)  # must not raise


class TestAcquireAsync:
    @pytest.mark.asyncio
    async def test_acquire_async_does_not_block_the_event_loop(self, fake_client, monkeypatch):
        import asyncio

        b = rl.BUCKETS[TEST_BUCKET]
        for _ in range(int(b.capacity)):
            rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)

        ticks = []

        async def ticker():
            for _ in range(20):
                ticks.append(time.monotonic())
                await asyncio.sleep(0.02)

        ticker_task = asyncio.create_task(ticker())
        await rl.acquire_async("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE, timeout=5)
        ticker_task.cancel()

        # The ticker must have gotten multiple chances to run while acquire_async
        # was waiting — proof the wait didn't block the loop.
        assert len(ticks) >= 2

    @pytest.mark.asyncio
    async def test_acquire_async_raises_on_timeout(self, fake_client):
        b = rl.BUCKETS[TEST_BUCKET]
        for _ in range(int(b.capacity)):
            rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)

        with pytest.raises(rl.RateLimitTimeout):
            await rl.acquire_async("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE, timeout=0)


class TestReset:
    def test_reset_restores_a_full_bucket(self, fake_client, clock):
        b = rl.BUCKETS[TEST_BUCKET]
        for _ in range(int(b.capacity)):
            rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE)
        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) > 0.0

        rl.reset("redis://fake", TEST_BUCKET)

        assert rl.try_acquire("redis://fake", TEST_BUCKET, lane=rl.Lane.INTERACTIVE) == 0.0


class TestBucketTable:
    """One bucket per external host; see specs/enrichment-rate-limiting.md."""

    def test_steam_web_cannot_exceed_the_daily_web_api_quota(self):
        b = rl.BUCKETS["steam_web"]
        assert (b.rate, b.capacity, b.reserve) == (1.0, 5, 2)
        assert b.rate * 86_400 <= 100_000

    def test_steam_web_is_the_only_api_steampowered_com_bucket(self):
        assert "steam_achievements" not in rl.BUCKETS

    def test_steam_store_stays_under_200_requests_per_5_minutes(self):
        assert rl.BUCKETS["steam_store"].rate * 300 <= 200

    def test_a_steam_web_429_penalty_drains_every_process(self, fake_server, monkeypatch, clock):
        a = fakeredis.FakeStrictRedis(server=fake_server)
        b = fakeredis.FakeStrictRedis(server=fake_server)
        clients = iter([a, b])
        monkeypatch.setattr(rl, "safe_redis_from_url", lambda url: next(clients))

        rl.penalize("redis://fake", "steam_web", 7.0)

        assert rl.try_acquire("redis://fake", "steam_web", lane=rl.Lane.INTERACTIVE) > 0.0


class TestExpiryIsAWholeNumber:
    """Redis's EXPIRE refuses a fractional number of seconds. One bucket's
    expiry used to work out to 181.8, which made every request for it fail."""

    @pytest.mark.parametrize("name", sorted(rl.BUCKETS))
    def test_every_bucket_has_a_whole_number_expiry(self, name):
        ttl = rl._ttl(rl.BUCKETS[name])
        assert ttl == int(ttl) and ttl >= 60

    def test_a_slow_bucket_can_be_acquired_against_a_strict_redis(self, fake_client, clock):
        # A 9 second gap is a rate of 0.111/s, so capacity / rate * 10 is a fraction before rounding.
        from services import call_policy
        wait = rl.try_acquire("redis://fake", call_policy._gap_bucket("nintendo"), lane=rl.Lane.INTERACTIVE)
        assert wait == 0.0

    def test_the_expiry_sent_to_redis_is_a_whole_number(self, fake_client, clock):
        seen = []
        real_eval = fake_client.eval

        def spy(script, numkeys, *args):
            seen.append(args)
            return real_eval(script, numkeys, *args)

        fake_client.eval = spy
        from services import call_policy
        rl.try_acquire("redis://fake", call_policy._gap_bucket("nintendo"), lane=rl.Lane.INTERACTIVE)
        ttl_arg = float(seen[0][-1])
        assert ttl_arg == int(ttl_arg)
