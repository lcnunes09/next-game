"""
The guarded call: Retry-After, jittered backoff, an escalating rest after repeated
slow-downs, a circuit breaker, and an immediate stop on a rejected sign-in
(specs/platform-call-safety.md, Phase 1b).

Time, sleeping and randomness are all passed in, so nothing here waits.
"""
import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("lupa")
import fakeredis  # noqa: E402

from services import call_guard as cg  # noqa: E402
from services import call_policy as cp  # noqa: E402

URL = "redis://fake"
DAY = 86_400
# 2026-12-26 12:00:00 UTC, so the next UTC midnight is 12 hours away.
NOON = 1_798_286_400.0


def reply(status=200, retry_after=None):
    headers = {} if retry_after is None else {"Retry-After": str(retry_after)}
    return SimpleNamespace(status_code=status, headers=headers)


class Script:
    """A request function that answers from a list, one item per call."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def acall(self):
        return self()


class Clock:
    def __init__(self, start=NOON):
        self.t = start
        self.slept = []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds

    async def asleep(self, seconds):
        self.sleep(seconds)


@pytest.fixture
def fake_client(monkeypatch):
    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    monkeypatch.setattr(cp, "safe_redis_from_url", wire)
    monkeypatch.setattr(cg, "safe_redis_from_url", wire)
    from services import rate_limiter as rl
    monkeypatch.setattr(rl, "safe_redis_from_url", wire)
    return client


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    # The gap wait is real time in the limiter; these tests are about the guard, so it is off.
    monkeypatch.setattr(cp, "wait_for_gap", lambda *a, **k: None)
    monkeypatch.delenv("NG_CALLS_MAX_ATTEMPTS", raising=False)
    for service in cp.SERVICES:
        for field in ("GAP_SECONDS", "SYNC_CAP", "DAY_CAP"):
            monkeypatch.delenv(f"NG_CALLS_{service.upper()}_{field}", raising=False)
    cp._warned.clear()


def guarded(service, request, clock, *, rng=lambda: 1.0, budget=None, auth_statuses=(401,), **kwargs):
    budget = budget or cp.CallBudget(URL, service)
    return cg.guarded_call(
        URL, budget, request, auth_statuses=auth_statuses, clock=clock.now,
        sleep=clock.sleep, rng=rng, **kwargs,
    )


class TestPlainOutcomes:
    def test_a_good_answer_is_returned_and_counted_once(self, fake_client, clock):
        request = Script(reply(200))
        assert guarded("xbox", request, clock).status_code == 200
        assert request.calls == 1
        assert cp.calls_today(URL, "xbox", now=NOON) == 1
        assert clock.slept == []

    def test_a_404_is_counted_but_is_not_a_failure(self, fake_client, clock):
        request = Script(reply(404), reply(404), reply(404), reply(404))
        for _ in range(4):
            assert guarded("xbox", request, clock).status_code == 404
        assert cp.calls_today(URL, "xbox", now=NOON) == 4
        assert cp.paused_until(URL, "xbox", now=NOON) is None


class TestRejectedSignIn:
    def test_it_stops_at_once_with_no_retry_and_no_wait(self, fake_client, clock):
        request = Script(reply(401), reply(200))
        with pytest.raises(cg.CallRejected) as rejected:
            guarded("xbox", request, clock)
        assert rejected.value.status == 401
        assert request.calls == 1
        assert clock.slept == []

    def test_a_rejection_is_not_counted_as_a_slow_down(self, fake_client, clock):
        for _ in range(3):
            with pytest.raises(cg.CallRejected):
                guarded("xbox", Script(reply(401)), clock)
        assert cp.paused_until(URL, "xbox", now=NOON) is None

    def test_a_client_can_name_more_rejecting_statuses(self, fake_client, clock):
        with pytest.raises(cg.CallRejected):
            guarded("xbox", Script(reply(403)), clock, auth_statuses=(401, 403))
        assert guarded("xbox", Script(reply(403)), clock).status_code == 403


class TestSlowDown:
    def test_it_waits_the_stated_time_then_tries_again(self, fake_client, clock):
        request = Script(reply(429, retry_after=7), reply(200))
        assert guarded("xbox", request, clock).status_code == 200
        assert clock.slept == [7.0]
        assert request.calls == 2
        assert cp.calls_today(URL, "xbox", now=NOON) == 2

    def test_a_503_with_a_wait_time_counts_as_a_slow_down(self, fake_client, clock):
        request = Script(reply(503, retry_after=3), reply(200))
        guarded("xbox", request, clock)
        assert clock.slept == [3.0]

    def test_a_wait_over_fifteen_minutes_becomes_a_rest_for_that_long(self, fake_client, clock):
        request = Script(reply(429, retry_after=3600), reply(200))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.PAUSED
        assert blocked.value.until == NOON + 3600
        assert request.calls == 1
        assert clock.slept == []

    def test_a_date_style_wait_time_is_understood(self, fake_client, clock):
        request = Script(
            SimpleNamespace(status_code=429, headers={"Retry-After": "Sat, 26 Dec 2026 12:00:09 GMT"}),
            reply(200),
        )
        guarded("xbox", request, clock)
        assert clock.slept == [9.0]

    def test_without_a_wait_time_it_backs_off_with_jitter(self, fake_client, clock):
        request = Script(reply(429), reply(429), reply(200))
        guarded("xbox", request, clock, rng=lambda: 0.5)
        # full jitter: half of min(60, 2 * 2^(attempt - 1)) -> 1 s, then 2 s
        assert clock.slept == [1.0, 2.0]

    def test_the_backoff_never_exceeds_a_minute(self):
        assert cg.backoff_seconds(10, rng=lambda: 1.0) == 60.0
        assert cg.backoff_seconds(1, rng=lambda: 1.0) == 2.0
        assert cg.backoff_seconds(3, rng=lambda: 0.0) == 0.0

    def test_running_out_of_attempts_reports_throttled(self, fake_client, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        request = Script(reply(429), reply(429))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.THROTTLED
        assert request.calls == 2

    def test_a_clean_answer_ends_the_streak(self, fake_client, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        for _ in range(2):
            with pytest.raises(cp.CallBlocked):
                guarded("xbox", Script(reply(429), reply(429)), clock)  # streak 2 each time, then...
            guarded("xbox", Script(reply(200)), clock)
        assert cp.paused_until(URL, "xbox", now=clock.now()) is None

    def test_attempts_are_capped_at_a_sane_maximum(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "50")
        assert cg.max_attempts() == cg.MAX_ATTEMPTS_CEILING
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "oops")
        assert cg.max_attempts() == 3


class TestRestAfterRepeatedSlowDowns:
    def _three_in_a_row(self, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "1")
        outcomes = []
        for _ in range(3):
            try:
                guarded("xbox", Script(reply(429)), clock)
            except cp.CallBlocked as blocked:
                outcomes.append(blocked)
        return outcomes

    def test_the_third_in_a_row_puts_the_service_to_rest_for_an_hour(self, fake_client, clock, monkeypatch):
        outcomes = self._three_in_a_row(clock, monkeypatch)
        assert [o.reason for o in outcomes] == [cp.THROTTLED, cp.THROTTLED, cp.PAUSED]
        assert outcomes[-1].until == NOON + 3600
        assert cp.pause_level(URL, "xbox") == 1

    def test_the_next_rest_is_six_hours_then_until_utc_midnight(self, fake_client, clock, monkeypatch):
        self._three_in_a_row(clock, monkeypatch)
        clock.t = NOON + 3601
        outcomes = self._three_in_a_row(clock, monkeypatch)
        assert outcomes[-1].until == NOON + 3601 + 6 * 3600
        clock.t = NOON + 3601 + 6 * 3600 + 1
        outcomes = self._three_in_a_row(clock, monkeypatch)
        assert outcomes[-1].until == (int(clock.t // DAY) + 1) * DAY

    def test_a_rested_service_is_not_called(self, fake_client, clock, monkeypatch):
        self._three_in_a_row(clock, monkeypatch)
        request = Script(reply(200))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.PAUSED
        assert request.calls == 0

    def test_a_clean_sync_resets_the_escalation(self, fake_client, clock, monkeypatch):
        self._three_in_a_row(clock, monkeypatch)
        cg.finish_sync(URL, "xbox", ok=True)
        assert cp.pause_level(URL, "xbox") == 0

    def test_a_failed_sync_keeps_the_level(self, fake_client, clock, monkeypatch):
        self._three_in_a_row(clock, monkeypatch)
        cg.finish_sync(URL, "xbox", ok=False)
        assert cp.pause_level(URL, "xbox") == 1


class TestServerErrorsAndTimeouts:
    def test_a_500_is_retried_with_backoff(self, fake_client, clock):
        request = Script(reply(500), reply(200))
        assert guarded("xbox", request, clock, rng=lambda: 0.5).status_code == 200
        assert clock.slept == [1.0]

    def test_a_dropped_connection_is_retried(self, fake_client, clock):
        request = Script(ConnectionError("reset"), reply(200))
        assert guarded("xbox", request, clock).status_code == 200
        assert request.calls == 2

    def test_a_timeout_is_retried(self, fake_client, clock):
        request = Script(TimeoutError("slow"), reply(200))
        assert guarded("xbox", request, clock).status_code == 200

    def test_running_out_of_attempts_is_a_failure_not_a_slow_down(self, fake_client, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")
        with pytest.raises(cg.CallFailed) as failed:
            guarded("xbox", Script(reply(502), reply(502)), clock)
        assert failed.value.status == 502

    def test_an_unrelated_error_is_not_swallowed(self, fake_client, clock):
        with pytest.raises(ValueError):
            guarded("xbox", Script(ValueError("bug")), clock)


class TestCapsApplyToEveryAttempt:
    def test_a_retry_cannot_pass_the_sync_cap(self, fake_client, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_XBOX_SYNC_CAP", "1")
        request = Script(reply(500), reply(200))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.SYNC_CAP
        assert request.calls == 1


class TestCircuitBreaker:
    def _open_it(self, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "1")
        # Five failures inside ten minutes, in separate calls, with clean answers
        # between so the slow-down streak never reaches its own limit.
        for i in range(cg.BREAKER_FAILURES):
            with pytest.raises(cg.CallFailed):
                guarded("xbox", Script(reply(500)), clock)
            if i < cg.BREAKER_FAILURES - 1:
                guarded("xbox", Script(reply(404)), clock)
            clock.t += 10

    def test_five_failures_in_ten_minutes_open_it(self, fake_client, clock, monkeypatch):
        self._open_it(clock, monkeypatch)
        request = Script(reply(200))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.BREAKER_OPEN
        assert request.calls == 0

    def test_failures_spread_over_more_than_ten_minutes_do_not(self, fake_client, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "1")
        for _ in range(cg.BREAKER_FAILURES + 2):
            with pytest.raises(cg.CallFailed):
                guarded("xbox", Script(reply(500)), clock)
            guarded("xbox", Script(reply(404)), clock)
            clock.t += 200
        assert guarded("xbox", Script(reply(200)), clock).status_code == 200

    def test_after_the_cool_down_one_trial_call_is_allowed(self, fake_client, clock, monkeypatch):
        self._open_it(clock, monkeypatch)
        clock.t += cg.BREAKER_OPEN_SECONDS + 1
        assert guarded("xbox", Script(reply(200)), clock).status_code == 200
        assert guarded("xbox", Script(reply(200)), clock).status_code == 200  # closed again

    def test_a_call_is_refused_while_another_holds_the_trial(self, fake_client, clock, monkeypatch):
        self._open_it(clock, monkeypatch)
        clock.t += cg.BREAKER_OPEN_SECONDS + 1
        assert cg.claim_trial(URL, "xbox", now=clock.t) is True
        request = Script(reply(200))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.BREAKER_OPEN
        assert request.calls == 0

    def test_only_one_trial_goes_through_at_a_time(self, fake_client, clock, monkeypatch):
        self._open_it(clock, monkeypatch)
        clock.t += cg.BREAKER_OPEN_SECONDS + 1
        assert cg.claim_trial(URL, "xbox", now=clock.t) is True
        assert cg.claim_trial(URL, "xbox", now=clock.t) is False

    def test_a_failed_trial_opens_it_again(self, fake_client, clock, monkeypatch):
        self._open_it(clock, monkeypatch)
        clock.t += cg.BREAKER_OPEN_SECONDS + 1
        with pytest.raises(cg.CallFailed):
            guarded("xbox", Script(reply(500)), clock)
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", Script(reply(200)), clock)
        assert blocked.value.reason == cp.BREAKER_OPEN

    def test_a_failed_trial_stores_a_fresh_cool_down(self, fake_client, clock, monkeypatch):
        """Checked on the stored end time, not on the follow-up refusal: a held trial claim
        also refuses the next call, which would hide a breaker that did not reopen."""
        self._open_it(clock, monkeypatch)
        clock.t += cg.BREAKER_OPEN_SECONDS + 1
        with pytest.raises(cg.CallFailed):
            guarded("xbox", Script(reply(500)), clock)
        stored = float(fake_client.get("calls:xbox:breaker"))
        assert stored == clock.t + cg.BREAKER_OPEN_SECONDS


class TestStatedWaits:
    @pytest.mark.parametrize("header", ["1e12", "1e300", "99999999999"])
    def test_an_absurd_wait_becomes_a_rest_of_at_most_a_day(self, fake_client, clock, header):
        request = Script(reply(429, retry_after=header))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.PAUSED
        assert blocked.value.until == NOON + cg.MAX_REST_SECONDS
        assert cp.paused_until(URL, "xbox", now=NOON + 1) == NOON + cg.MAX_REST_SECONDS

    @pytest.mark.parametrize("header", ["1e12", "99999999999"])
    def test_an_absurd_wait_on_the_third_slow_down_is_still_capped_at_a_day(self, fake_client, clock, header):
        fake_client.set("calls:xbox:streak", 2)
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", Script(reply(429, retry_after=header)), clock)
        assert blocked.value.until <= NOON + cg.MAX_REST_SECONDS
        assert cp.paused_until(URL, "xbox", now=NOON + 1) <= NOON + cg.MAX_REST_SECONDS

    def test_the_rest_level_is_kept_as_long_as_a_level_set_directly(self, fake_client, clock):
        fake_client.set("calls:xbox:streak", 2)
        with pytest.raises(cp.CallBlocked):
            guarded("xbox", Script(reply(429)), clock)
        assert fake_client.ttl("calls:xbox:pause_level") == cp.DAY_COUNT_TTL_SECONDS

    def test_an_infinite_or_unreadable_wait_is_treated_as_no_header(self, fake_client, clock):
        request = Script(reply(429, retry_after="inf"), reply(429, retry_after="soon"), reply(200))
        guarded("xbox", request, clock, rng=lambda: 0.5)
        assert clock.slept == [1.0, 2.0]

    @pytest.mark.parametrize("header", ["0", "-5", "Sat, 26 Dec 2026 11:00:00 GMT"])
    def test_a_zero_or_past_wait_still_waits_a_second(self, fake_client, clock, header):
        guarded("xbox", Script(reply(429, retry_after=header), reply(200)), clock)
        assert clock.slept == [cg.MIN_RETRY_WAIT_SECONDS]

    def test_a_slow_down_slows_every_process_through_the_shared_bucket(self, fake_client, clock):
        cp._gap_bucket("xbox")
        guarded("xbox", Script(reply(429, retry_after=7), reply(200)), clock)
        tokens = float(fake_client.hget("ratelimit:calls_xbox", "tokens"))
        assert tokens == pytest.approx(-7 / 3.0, abs=0.01)


class TestRestFollowsWhatTheServiceSaid:
    def _strikes(self, clock, monkeypatch, header):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "1")
        last = None
        for _ in range(3):
            try:
                guarded("xbox", Script(reply(429, retry_after=header)), clock)
            except cp.CallBlocked as blocked:
                last = blocked
        return last

    def test_a_short_stated_wait_does_not_shorten_the_step(self, fake_client, clock, monkeypatch):
        last = self._strikes(clock, monkeypatch, 30)
        assert last.reason == cp.PAUSED
        assert last.until == NOON + 3600

    def test_a_longer_stated_wait_is_not_cut_to_the_step(self, fake_client, clock, monkeypatch):
        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "1")
        for _ in range(2):
            with pytest.raises(cp.CallBlocked):
                guarded("xbox", Script(reply(429)), clock)
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", Script(reply(429, retry_after=7200)), clock)
        assert blocked.value.until == NOON + 7200

    def test_two_callers_failing_together_move_up_one_step_not_two(self, fake_client, clock):
        budget = cp.CallBudget(URL, "xbox")
        first = cg._Guard(URL, budget, (401,), clock.now, lambda: 1.0)
        second = cg._Guard(URL, budget, (401,), clock.now, lambda: 1.0)
        until_first = first._escalate(NOON, None)
        until_second = second._escalate(NOON, None)
        assert until_first == until_second == NOON + 3600
        assert cp.pause_level(URL, "xbox") == 1


class TestSharedStateGoesWrong:
    def test_a_failing_bucket_update_does_not_break_the_call(self, fake_client, clock, monkeypatch):
        import redis
        from services import rate_limiter as rl

        cp._gap_bucket("xbox")

        def boom(*args, **kwargs):
            raise redis.ConnectionError("gone")

        monkeypatch.setattr(rl, "penalize", boom)
        assert guarded("xbox", Script(reply(429, retry_after=2), reply(200)), clock).status_code == 200

    def test_a_gap_wait_that_times_out_is_reported_as_throttled(self, fake_client, clock, monkeypatch):
        from services import rate_limiter as rl

        def timeout(*args, **kwargs):
            raise rl.RateLimitTimeout("busy")

        monkeypatch.setattr(cp, "wait_for_gap", timeout)
        request = Script(reply(200))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.THROTTLED
        assert request.calls == 0

    def test_with_redis_down_account_routes_make_no_call(self, monkeypatch, clock):
        monkeypatch.setattr(cp, "safe_redis_from_url", lambda url: _BrokenRedis())
        monkeypatch.setattr(cg, "safe_redis_from_url", lambda url: _BrokenRedis())
        request = Script(reply(200))
        with pytest.raises(cp.CallBlocked) as blocked:
            guarded("xbox", request, clock)
        assert blocked.value.reason == cp.REDIS_UNAVAILABLE
        assert request.calls == 0

    def test_with_redis_down_metadata_services_still_retry(self, monkeypatch, clock):
        monkeypatch.setattr(cp, "safe_redis_from_url", lambda url: _BrokenRedis())
        monkeypatch.setattr(cg, "safe_redis_from_url", lambda url: _BrokenRedis())
        request = Script(reply(429, retry_after=2), reply(200))
        assert guarded("igdb", request, clock).status_code == 200
        assert clock.slept == [2.0]


class _BrokenRedis:
    def _fail(self, *args, **kwargs):
        import redis

        raise redis.ConnectionError("connection refused")

    get = hget = eval = set = delete = pipeline = incr = expire = zadd = exists = _fail


class TestAttemptsSetting:
    def test_a_value_above_the_maximum_is_clamped_and_warned_about(self, monkeypatch, caplog):
        import logging

        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "50")
        with caplog.at_level(logging.WARNING):
            cp.check_settings()
        assert "NG_CALLS_MAX_ATTEMPTS" in caplog.text


class TestAsyncVariant:
    def test_it_retries_like_the_sync_one(self, fake_client, clock):
        request = Script(reply(429, retry_after=2), reply(200))
        result = asyncio.run(cg.guarded_call_async(
            URL, cp.CallBudget(URL, "xbox"), request.acall, auth_statuses=(401,),
            clock=clock.now, sleep=clock.asleep, rng=lambda: 1.0,
        ))
        assert result.status_code == 200
        assert clock.slept == [2.0]

    def test_it_stops_at_once_on_a_rejected_sign_in(self, fake_client, clock):
        request = Script(reply(401), reply(200))
        with pytest.raises(cg.CallRejected):
            asyncio.run(cg.guarded_call_async(
                URL, cp.CallBudget(URL, "xbox"), request.acall, auth_statuses=(401,),
                clock=clock.now, sleep=clock.asleep, rng=lambda: 1.0,
            ))
        assert request.calls == 1
