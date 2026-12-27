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
  then 6 hours, then until the next UTC midnight, or for the wait the service just
  stated if that is longer (never over a day); a clean sync starts over;
- five failures within ten minutes open the circuit breaker for 15 minutes, after
  which exactly one trial call decides whether it closes.

While Redis is down the account routes make no call at all (CallBudget fails closed);
the free metadata services carry on with only the attempt limit, so there is no
streak, rest or breaker until Redis is back. A trial call that gets any answer other
than a slow-down or server error (a 4xx included) closes the breaker. A client's
`auth_statuses` are checked before everything else, so a status listed there is a
rejected sign-in even if it would otherwise count as a failure.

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
DEFAULT_ATTEMPTS = cp.DEFAULT_ATTEMPTS
MAX_ATTEMPTS_CEILING = cp.MAX_ATTEMPTS_CEILING
#: No stated wait is ever shorter than this, so a header cannot turn retries into a burst.
MIN_RETRY_WAIT_SECONDS = 1.0
#: A rest asked for by the service is never longer than a day; nothing overrides a rest, so
#: an absurd header must not become one.
MAX_REST_SECONDS = 86_400.0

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


#: Rests the service in one step: if a rest is already running it returns that end time;
#: otherwise it takes the step for the stored level (or the stated wait, if longer), stores
#: the rest and raises the level.
_LUA_ESCALATE = """
local current = tonumber(redis.call('HGET', KEYS[1], 'until'))
local now = tonumber(ARGV[1])
if current and current > now then return tostring(current) end
local level = tonumber(redis.call('GET', KEYS[2]) or '0')
local index = math.min(level, 2) + 4
local seconds = tonumber(ARGV[index])
local wanted = tonumber(ARGV[2])
if wanted > seconds then seconds = wanted end
local finish = now + seconds
redis.call('HSET', KEYS[1], 'until', tostring(finish))
redis.call('EXPIRE', KEYS[1], math.ceil(seconds))
redis.call('SET', KEYS[2], tostring(level + 1), 'EX', tonumber(ARGV[3]))
return tostring(finish)
"""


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


max_attempts = cp.max_attempts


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

    def __init__(self, redis_url, budget: cp.CallBudget, auth_statuses, clock, rng, attempts: Optional[int] = None):
        self.url = redis_url
        self.budget = budget
        self.service = budget.service
        self.auth_statuses = tuple(auth_statuses)
        self.clock = clock
        self.rng = rng
        self.attempts = attempts if attempts is not None else max_attempts()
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
            raise cp.CallBlocked(self.service, cp.PAUSED, self._escalate(now, retry_after))
        if kind == THROTTLED_KIND and retry_after is not None and retry_after > RETRY_AFTER_MAX_SECONDS:
            rest = min(retry_after, MAX_REST_SECONDS)
            cp.pause(self.url, self.service, rest, now=now)
            raise cp.CallBlocked(self.service, cp.PAUSED, now + rest)
        if attempt >= self.attempts:
            if kind == THROTTLED_KIND:
                raise cp.CallBlocked(self.service, cp.THROTTLED)
            raise CallFailed(self.service, kind, status)
        wait = backoff_seconds(attempt, self.rng) if retry_after is None else max(retry_after, MIN_RETRY_WAIT_SECONDS)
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

    def _escalate(self, now: float, stated: Optional[float]) -> float:
        """Rest the service, one step longer than the last rest. One script does it, so
        two callers failing together move up one step, not two, and share one end time."""
        steps = [step if step is not None else _next_utc_midnight(now) - now for step in PAUSE_STEPS]
        wanted = min(stated, MAX_REST_SECONDS) if stated is not None else 0.0
        client = self.client
        if client is None:
            return now + max(steps[0], wanted)
        try:
            until = float(client.eval(
                _LUA_ESCALATE, 2, _key(self.service, "pause"), _key(self.service, "pause_level"),
                repr(now), repr(wanted), cp.DAY_COUNT_TTL_SECONDS, *[repr(step) for step in steps],
            ))
            client.delete(_key(self.service, "streak"))
        except (redis.RedisError, ValueError):
            return now + max(steps[0], wanted)
        logger.warning("%s: resting for %d minutes after repeated slow-downs", self.service, int((until - now) // 60))
        return until

    def _slow_every_process(self, seconds: float) -> None:
        bucket = next((b for b in (self.service, f"calls_{self.service}") if b in rate_limiter.BUCKETS), None)
        if bucket is not None:
            try:
                rate_limiter.penalize(self.url, bucket, seconds)
            except redis.RedisError:
                logger.warning("%s: could not slow the other processes down", self.service)


def _make_guard(redis_url, budget, auth_statuses, clock, rng, attempts: Optional[int] = None) -> _Guard:
    return _Guard(redis_url, budget, auth_statuses, clock, rng, attempts)


# ── For libraries that send the request themselves ───────────────────────────
# PSNAWP raises on a slow-down and gives no headers, so the retry loops above do
# not fit. These three calls give it the same rules: refuse before sending (caps,
# rests, breaker), count what went out, and feed slow-downs into the same streak.

def begin_call(redis_url: Optional[str], budget: cp.CallBudget) -> _Guard:
    """Check the rules before a request. Raises `CallBlocked`; otherwise returns the token for `end_call`."""
    guard = _make_guard(redis_url, budget, (401,), time.time, random.random)
    guard.before()
    return guard


def end_call(guard: _Guard, failure_kind: Optional[str] = None, status: Optional[int] = None) -> None:
    """Count a request that went out. A `failure_kind` (THROTTLED_KIND, SERVER_KIND, TIMEOUT_KIND)
    feeds the streak, rest and breaker; no kind means it succeeded."""
    guard.sent()
    if failure_kind is None:
        guard.succeeded()
        return
    try:
        guard.failed(failure_kind, status, None, guard.attempts)
    except (cp.CallBlocked, CallFailed):
        pass  # the rest is stored; the caller still reports the original error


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
    pace: Optional[Callable[[], None]] = None,
    attempts: Optional[int] = None,
):
    """Make one call under the policy and return the response, or raise
    CallBlocked (refused or resting), CallRejected (sign-in rejected) or CallFailed.

    `pace` runs before every attempt for a service that keeps its own bucket, and
    `attempts` overrides the setting for one call (1 where a person is waiting).
    """
    guard = _make_guard(redis_url, budget, auth_statuses, clock, rng, attempts)
    transient = (TimeoutError, ConnectionError) + tuple(retry_on)
    attempt = 0
    while True:
        attempt += 1
        guard.before()
        if budget.service in cp.GAP_BUCKETED:
            try:
                cp.wait_for_gap(redis_url, budget.service)
            except rate_limiter.RateLimitTimeout:
                raise cp.CallBlocked(budget.service, cp.THROTTLED) from None
        if pace is not None:
            pace()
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
    pace: Optional[Callable[[], Awaitable[None]]] = None,
    attempts: Optional[int] = None,
):
    """The same as `guarded_call` for an `async` request function.

    `pace` is awaited before every attempt for a service that keeps its own bucket;
    what it raises (for example a timeout waiting for a token) is not caught here, so
    the caller sees that no request was sent. `attempts` overrides the setting for
    one call, for example 1 where a person is waiting.
    """
    guard = _make_guard(redis_url, budget, auth_statuses, clock, rng, attempts)
    transient = (TimeoutError, ConnectionError) + tuple(retry_on)
    attempt = 0
    while True:
        attempt += 1
        guard.before()
        if budget.service in cp.GAP_BUCKETED:
            try:
                await asyncio.to_thread(cp.wait_for_gap, redis_url, budget.service)
            except rate_limiter.RateLimitTimeout:
                raise cp.CallBlocked(budget.service, cp.THROTTLED) from None
        if pace is not None:
            await pace()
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
