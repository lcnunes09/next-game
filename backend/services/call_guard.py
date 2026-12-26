"""
The one place an outbound call to a platform or metadata service is made safely.

`guarded_call` (and `guarded_call_async`) wrap a request function so every client
gets the same rules, on top of the counts, caps and pauses in call_policy.py
(specs/platform-call-safety.md):

- a call is refused before it goes out when the service is resting, a cap is
  spent, or its circuit breaker is open;
- a rejected sign-in (401 by default) stops at once, with no retry and no wait,
  so a bad token is never retried into a lockout;
- a 429, or a 503 that names a wait, waits the time the service stated (up to 15
  minutes; a longer wait becomes a rest for that long), and every process backs
  off together;
- other slow-downs, server errors and dropped connections wait with exponential
  backoff and full jitter;
- three slow-downs or server errors in a row put the service to rest for 1 hour,
  then 6 hours, then until the next UTC midnight; a clean sync starts over;
- five failures within ten minutes open the circuit breaker for 15 minutes, after
  which exactly one trial call decides whether it closes.

A 404 or any other client error is returned as it is: it still counts as a call
but is neither a slow-down nor a failure. Time, sleeping and randomness are
passed in so tests never wait.
"""
from __future__ import annotations

import asyncio
import logging
import math
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Awaitable, Callable, Optional

import redis

from services import call_policy as cp
from services import rate_limiter
from services.redis_client import safe_redis_from_url

logger = logging.getLogger(__name__)

#: Longest a stated wait is honoured as a wait; a longer one becomes a rest.
RETRY_AFTER_MAX_SECONDS = 15 * 60
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_FACTOR = 2.0
BACKOFF_MAX_SECONDS = 60.0
DEFAULT_ATTEMPTS = 3
MAX_ATTEMPTS_CEILING = 5

#: Slow-downs or server errors in a row before the service is put to rest.
STREAK_LIMIT = 3
#: Rest steps in seconds; None means until the next UTC midnight.
PAUSE_STEPS: tuple[Optional[int], ...] = (3_600, 21_600, None)

BREAKER_FAILURES = 5
BREAKER_WINDOW_SECONDS = 10 * 60
BREAKER_OPEN_SECONDS = 15 * 60
#: How long one claimed trial call holds the others back.
TRIAL_CLAIM_SECONDS = 60
STATE_TTL_SECONDS = 86_400

THROTTLED_KIND = "throttled"
SERVER_KIND = "server_error"
TIMEOUT_KIND = "timeout"


class CallRejected(RuntimeError):
    """The service rejected the sign-in (an `auth_statuses` answer). Never retried."""

    def __init__(self, service: str, status: int):
        self.service = service
        self.status = status
        super().__init__(f"{service}: sign-in rejected (HTTP {status})")


class CallFailed(RuntimeError):
    """Attempts ran out on server errors or dropped connections. The sign-in is fine."""

    def __init__(self, service: str, kind: str, status: Optional[int] = None):
        self.service = service
        self.kind = kind
        self.status = status
        super().__init__(f"{service}: call failed ({kind}{'' if status is None else f', HTTP {status}'})")


def max_attempts() -> int:
    value = cp._read_number("NG_CALLS_MAX_ATTEMPTS")
    if value is None:
        return DEFAULT_ATTEMPTS
    return max(1, min(int(value), MAX_ATTEMPTS_CEILING))


def backoff_seconds(attempt: int, rng: Callable[[], float] = random.random) -> float:
    """Full jitter: a random wait up to min(60, 2 * 2^(attempt - 1)) seconds."""
    ceiling = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * BACKOFF_FACTOR ** (attempt - 1))
    return rng() * ceiling


def parse_retry_after(headers: Any, now: float) -> Optional[float]:
    """Seconds to wait from a Retry-After header (a number of seconds or an HTTP date)."""
    raw = None
    if headers is not None:
        raw = headers.get("Retry-After") if hasattr(headers, "get") else None
    if raw is None:
        return None
    text = str(raw).strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = moment.timestamp() - now
    return max(0.0, seconds) if math.isfinite(seconds) else None


# ── shared state in Redis (every read and write survives Redis being down) ─────

def _client(redis_url: Optional[str]):
    return safe_redis_from_url(redis_url) if redis_url else None


def _key(service: str, name: str) -> str:
    return f"calls:{service}:{name}"


def _next_utc_midnight(now: float) -> float:
    return (int(now // 86_400) + 1) * 86_400.0


def claim_trial(redis_url: Optional[str], service: str, *, now: Optional[float] = None) -> bool:
    """True for exactly one caller at a time while the breaker is half open."""
    client = _client(redis_url)
    if client is None:
        return True
    try:
        return bool(client.set(_key(service, "trial_claim"), "1", nx=True, ex=TRIAL_CLAIM_SECONDS))
    except redis.RedisError:
        return True


def finish_sync(redis_url: Optional[str], service: str, *, ok: bool) -> None:
    """Call when a sync ends. A clean one starts the rest steps over."""
    if not ok:
        return
    cp.set_pause_level(redis_url, service, 0)
    client = _client(redis_url)
    if client is not None:
        try:
            client.delete(_key(service, "streak"))
        except redis.RedisError:
            pass


class _Guard:
    """The state machine behind both call loops: what to do before an attempt and
    after each answer. It holds no I/O of its own beyond Redis."""

    def __init__(self, redis_url, budget: cp.CallBudget, auth_statuses, clock, rng):
        self.url = redis_url
        self.budget = budget
        self.service = budget.service
        self.auth_statuses = tuple(auth_statuses)
        self.clock = clock
        self.rng = rng
        self.attempts = max_attempts()
        self.trial = False
        self.client = _client(redis_url)

    # -- before an attempt -------------------------------------------------

    def before(self) -> None:
        now = self.clock()
        self.budget.before_call(now=now)
        self._check_breaker(now)

    def _check_breaker(self, now: float) -> None:
        if self.client is None:
            return
        try:
            raw = self.client.get(_key(self.service, "breaker"))
            until = float(raw) if raw is not None else None
            if until is not None and until > now:
                raise cp.CallBlocked(self.service, cp.BREAKER_OPEN, until)
            if self.client.exists(_key(self.service, "breaker_trial")):
                if not claim_trial(self.url, self.service, now=now):
                    raise cp.CallBlocked(self.service, cp.BREAKER_OPEN, now + TRIAL_CLAIM_SECONDS)
                self.trial = True
        except (redis.RedisError, ValueError):
            return

    def sent(self) -> None:
        self.budget.after_call(now=self.clock())

    # -- after an attempt --------------------------------------------------

    def classify(self, response) -> Optional[str]:
        """None for an answer to hand back, else the kind of failure."""
        status = response.status_code
        if status in self.auth_statuses:
            raise CallRejected(self.service, status)
        if status == 429:
            return THROTTLED_KIND
        if status == 503 and parse_retry_after(response.headers, self.clock()) is not None:
            return THROTTLED_KIND
        if status >= 500:
            return SERVER_KIND
        return None

    def succeeded(self) -> None:
        if self.client is None:
            return
        try:
            self.client.delete(_key(self.service, "streak"))
            if self.trial:
                self.client.delete(
                    _key(self.service, "breaker"), _key(self.service, "breaker_trial"),
                    _key(self.service, "failures"), _key(self.service, "trial_claim"),
                )
        except redis.RedisError:
            pass

    def failed(self, kind: str, status: Optional[int], retry_after: Optional[float], attempt: int) -> float:
        """Record a failure and decide the wait before the next attempt, or raise."""
        now = self.clock()
        streak = self._record_failure(now)
        if streak >= STREAK_LIMIT:
            raise cp.CallBlocked(self.service, cp.PAUSED, self._escalate(now))
        if kind == THROTTLED_KIND and retry_after is not None and retry_after > RETRY_AFTER_MAX_SECONDS:
            cp.pause(self.url, self.service, retry_after, now=now)
            raise cp.CallBlocked(self.service, cp.PAUSED, now + retry_after)
        if attempt >= self.attempts:
            if kind == THROTTLED_KIND:
                raise cp.CallBlocked(self.service, cp.THROTTLED)
            raise CallFailed(self.service, kind, status)
        wait = retry_after if retry_after is not None else backoff_seconds(attempt, self.rng)
        if kind == THROTTLED_KIND:
            self._slow_every_process(wait)
        return wait

    def _record_failure(self, now: float) -> int:
        if self.client is None:
            return 0
        try:
            streak_key = _key(self.service, "streak")
            streak = int(self.client.incr(streak_key))
            self.client.expire(streak_key, STATE_TTL_SECONDS)
            failures_key = _key(self.service, "failures")
            self.client.zadd(failures_key, {f"{now}:{random.getrandbits(32)}": now})
            self.client.zremrangebyscore(failures_key, 0, now - BREAKER_WINDOW_SECONDS)
            self.client.expire(failures_key, STATE_TTL_SECONDS)
            if self.trial or self.client.zcard(failures_key) >= BREAKER_FAILURES:
                self._open_breaker(now)
            return streak
        except redis.RedisError:
            return 0

    def _open_breaker(self, now: float) -> None:
        until = now + BREAKER_OPEN_SECONDS
        self.client.set(_key(self.service, "breaker"), repr(until), ex=BREAKER_OPEN_SECONDS)
        self.client.set(_key(self.service, "breaker_trial"), "1", ex=STATE_TTL_SECONDS)
        self.client.delete(_key(self.service, "trial_claim"))
        logger.warning("%s: circuit breaker open for %d minutes", self.service, BREAKER_OPEN_SECONDS // 60)

    def _escalate(self, now: float) -> float:
        level = cp.pause_level(self.url, self.service)
        step = PAUSE_STEPS[min(level, len(PAUSE_STEPS) - 1)]
        seconds = step if step is not None else _next_utc_midnight(now) - now
        cp.pause(self.url, self.service, seconds, now=now)
        cp.set_pause_level(self.url, self.service, level + 1)
        if self.client is not None:
            try:
                self.client.delete(_key(self.service, "streak"))
            except redis.RedisError:
                pass
        logger.warning("%s: resting for %d minutes after repeated slow-downs", self.service, int(seconds // 60))
        return now + seconds

    def _slow_every_process(self, seconds: float) -> None:
        bucket = f"calls_{self.service}"
        if bucket in rate_limiter.BUCKETS:
            rate_limiter.penalize(self.url, bucket, seconds)


def _make_guard(redis_url, budget, auth_statuses, clock, rng) -> _Guard:
    return _Guard(redis_url, budget, auth_statuses, clock, rng)


def guarded_call(
    redis_url: Optional[str],
    budget: cp.CallBudget,
    request: Callable[[], Any],
    *,
    auth_statuses: tuple[int, ...] = (401,),
    retry_on: tuple[type[BaseException], ...] = (),
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
):
    """Make one call under the policy and return the response, or raise
    CallBlocked (refused or resting), CallRejected (sign-in rejected) or CallFailed."""
    guard = _make_guard(redis_url, budget, auth_statuses, clock, rng)
    transient = (TimeoutError, ConnectionError) + tuple(retry_on)
    attempt = 0
    while True:
        attempt += 1
        guard.before()
        if budget.service in cp.GAP_BUCKETED:
            cp.wait_for_gap(redis_url, budget.service)
        try:
            response = request()
        except transient:
            guard.sent()
            sleep(guard.failed(TIMEOUT_KIND, None, None, attempt))
            continue
        except BaseException:
            guard.sent()
            raise
        guard.sent()
        kind = guard.classify(response)
        if kind is None:
            guard.succeeded()
            return response
        retry_after = parse_retry_after(response.headers, clock())
        sleep(guard.failed(kind, response.status_code, retry_after, attempt))


async def guarded_call_async(
    redis_url: Optional[str],
    budget: cp.CallBudget,
    request: Callable[[], Awaitable[Any]],
    *,
    auth_statuses: tuple[int, ...] = (401,),
    retry_on: tuple[type[BaseException], ...] = (),
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: Callable[[], float] = random.random,
):
    """The same as `guarded_call` for an `async` request function."""
    guard = _make_guard(redis_url, budget, auth_statuses, clock, rng)
    transient = (TimeoutError, ConnectionError) + tuple(retry_on)
    attempt = 0
    while True:
        attempt += 1
        guard.before()
        if budget.service in cp.GAP_BUCKETED:
            await asyncio.to_thread(cp.wait_for_gap, redis_url, budget.service)
        try:
            response = await request()
        except transient:
            guard.sent()
            await sleep(guard.failed(TIMEOUT_KIND, None, None, attempt))
            continue
        except BaseException:
            guard.sent()
            raise
        guard.sent()
        kind = guard.classify(response)
        if kind is None:
            guard.succeeded()
            return response
        retry_after = parse_retry_after(response.headers, clock())
        await sleep(guard.failed(kind, response.status_code, retry_after, attempt))
