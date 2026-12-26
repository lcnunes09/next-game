"""
One outbound-call policy for every platform and metadata service.

The Xbox, PlayStation and Nintendo routes are unofficial, and the metadata
services are used beyond what their publishers document. This module holds what
every client shares: how many calls were made today, a cap per sync and per day,
a pause a service can be put on, and the limits themselves, read from the
environment with a hard ceiling so a fork can slow things down freely but cannot
easily hammer a service. See specs/platform-call-safety.md.

Redis holds the shared state because a Celery task and the API are separate
processes. When Redis is unreachable the unofficial account routes (Xbox,
PlayStation, Nintendo) fail closed — with no way to count, no call is made — and
the free metadata services degrade to the per-sync cap only, as rate_limiter.py
already does for them.

Limits come from NG_CALLS_<SERVICE>_GAP_SECONDS, _SYNC_CAP and _DAY_CAP. A cap
above its ceiling is clamped, a gap faster than the default is raised to it, and
an unusable value falls back to the default; each is logged once.
"""
from __future__ import annotations

import logging
import math
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from services import rate_limiter
from services.redis_client import safe_redis_from_url

logger = logging.getLogger(__name__)

# Why a call was refused.
SYNC_CAP = "sync_cap"
DAILY_CAP = "daily_cap"
PAUSED = "paused"
REDIS_UNAVAILABLE = "redis_unavailable"

#: Day counts live this long, so old days clean themselves up.
DAY_COUNT_TTL_SECONDS = 3 * 86_400
#: A service at or above this share of its day cap reads as "slowed".
SLOWED_SHARE = 0.8


@dataclass(frozen=True)
class ServiceSpec:
    """Defaults and ceilings for one service. Caps are real outbound requests."""

    name: str
    account_route: bool  # unofficial account route: fails closed when Redis is down
    gap_seconds: float
    sync_cap: int
    sync_ceiling: int
    day_cap: int
    day_ceiling: int


@dataclass(frozen=True)
class Limits:
    gap_seconds: float
    sync_cap: int
    day_cap: int


def _spec(name, account_route, gap, sync, sync_max, day, day_max) -> ServiceSpec:
    return ServiceSpec(name, account_route, gap, sync, sync_max, day, day_max)


#: Conservative defaults with higher ceilings. Basis for each number is in
#: specs/platform-call-safety.md; all of them may change without notice.
SERVICES: dict[str, ServiceSpec] = {
    s.name: s
    for s in (
        _spec("xbox", True, 3.0, 300, 600, 600, 1_200),
        _spec("psn", True, 3.0, 60, 100, 200, 300),
        _spec("nintendo", True, 9.0, 40, 80, 100, 200),
        _spec("steam_web", False, 1.0, 3_000, 5_000, 50_000, 90_000),
        _spec("steam_store", False, 1.7, 300, 600, 2_000, 4_000),
        _spec("steamspy", False, 1.0, 300, 600, 2_000, 4_000),
        _spec("igdb", False, 0.3, 2_000, 4_000, 20_000, 40_000),
        _spec("hltb", False, 2.0, 200, 400, 1_500, 3_000),
    )
}

#: Services whose spacing this module enforces itself, with a bucket that holds
#: one call. The others keep the buckets rate_limiter.py already defines.
GAP_BUCKETED = frozenset({"xbox"})


class UnknownService(KeyError):
    pass


class CallBlocked(RuntimeError):
    """A call was refused before it was made. `reason` is one of the constants above."""

    def __init__(self, service: str, reason: str, until: Optional[float] = None):
        self.service = service
        self.reason = reason
        self.until = until
        super().__init__(f"{service}: call blocked ({reason})")


_warned: set[str] = set()


def _warn_once(setting: str, message: str, *args) -> None:
    if setting in _warned:
        return
    _warned.add(setting)
    logger.warning(message, setting, *args)


def _read_number(setting: str) -> Optional[float]:
    raw = os.environ.get(setting)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value <= 0:
        _warn_once(setting, "%s is not a positive number; using the default.")
        return None
    return value


def _spec_for(service: str) -> ServiceSpec:
    try:
        return SERVICES[service]
    except KeyError:
        raise UnknownService(f"no call policy for {service!r}") from None


def _cap(setting: str, default: int, ceiling: int) -> int:
    value = _read_number(setting)
    if value is None:
        return default
    if value > ceiling:
        _warn_once(setting, "%s is above its fixed maximum of %d; using the maximum.", ceiling)
        return ceiling
    return max(1, int(value))


def limits_for(service: str) -> Limits:
    spec = _spec_for(service)
    prefix = f"NG_CALLS_{service.upper()}_"
    gap = _read_number(prefix + "GAP_SECONDS")
    if gap is not None and gap < spec.gap_seconds:
        _warn_once(prefix + "GAP_SECONDS", "%s is faster than the default of %.1f s; using the default.", spec.gap_seconds)
        gap = None
    return Limits(
        gap_seconds=gap if gap is not None else spec.gap_seconds,
        sync_cap=_cap(prefix + "SYNC_CAP", spec.sync_cap, spec.sync_ceiling),
        day_cap=_cap(prefix + "DAY_CAP", spec.day_cap, spec.day_ceiling),
    )


def check_settings() -> None:
    """Read every limit once, so a value that had to be corrected is logged at startup."""
    for service in SERVICES:
        limits_for(service)


# ── Redis state ──────────────────────────────────────────────────────────────

def _day(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")


def _day_key(service: str, now: float) -> str:
    return f"calls:{service}:{_day(now)}"


def _pause_key(service: str) -> str:
    return f"calls:{service}:pause"


def _client(redis_url: Optional[str]):
    return safe_redis_from_url(redis_url) if redis_url else None


def record_call(redis_url: Optional[str], service: str, *, now: Optional[float] = None) -> None:
    """Count one real outbound request for today (UTC). No-op when Redis is down."""
    _spec_for(service)
    client = _client(redis_url)
    if client is None:
        return
    key = _day_key(service, now if now is not None else time.time())
    pipe = client.pipeline()
    pipe.incr(key)
    pipe.expire(key, DAY_COUNT_TTL_SECONDS)
    pipe.execute()


def calls_today(redis_url: Optional[str], service: str, *, now: Optional[float] = None) -> Optional[int]:
    """Calls made today (UTC), or None when the count cannot be read."""
    _spec_for(service)
    client = _client(redis_url)
    if client is None:
        return None
    raw = client.get(_day_key(service, now if now is not None else time.time()))
    return int(raw) if raw is not None else 0


def pause(redis_url: Optional[str], service: str, seconds: float, *, now: Optional[float] = None) -> None:
    """Put a service on pause for `seconds`, shared by every process. Never shortens a longer pause."""
    _spec_for(service)
    client = _client(redis_url)
    if client is None:
        return
    now = now if now is not None else time.time()
    until = now + seconds
    current = paused_until(redis_url, service, now=now)
    if current is not None and current >= until:
        return
    client.set(_pause_key(service), repr(until), ex=max(1, math.ceil(seconds)))


def paused_until(redis_url: Optional[str], service: str, *, now: Optional[float] = None) -> Optional[float]:
    _spec_for(service)
    client = _client(redis_url)
    if client is None:
        return None
    raw = client.get(_pause_key(service))
    if raw is None:
        return None
    until = float(raw)
    return until if until > (now if now is not None else time.time()) else None


# ── One run's allowance ──────────────────────────────────────────────────────

class CallBudget:
    """
    The allowance of one sync run for one service.

    Call `before_call()` ahead of each real request and `after_call()` once it
    went out. `before_call()` raises `CallBlocked` when the service is paused,
    the run has used its sync cap, today's cap is spent, or an account route
    cannot be counted because Redis is down.
    """

    def __init__(self, redis_url: Optional[str], service: str):
        self._url = redis_url
        self.service = service
        self._spec = _spec_for(service)
        self.limits = limits_for(service)
        self.sync_calls = 0

    def before_call(self, *, now: Optional[float] = None) -> None:
        now = now if now is not None else time.time()
        if _client(self._url) is None:
            if self._spec.account_route:
                raise CallBlocked(self.service, REDIS_UNAVAILABLE)
        else:
            until = paused_until(self._url, self.service, now=now)
            if until is not None:
                raise CallBlocked(self.service, PAUSED, until)
            if (calls_today(self._url, self.service, now=now) or 0) >= self.limits.day_cap:
                raise CallBlocked(self.service, DAILY_CAP)
        if self.sync_calls >= self.limits.sync_cap:
            raise CallBlocked(self.service, SYNC_CAP)

    def after_call(self, *, now: Optional[float] = None) -> None:
        self.sync_calls += 1
        record_call(self._url, self.service, now=now)


# ── Spacing ──────────────────────────────────────────────────────────────────

def _gap_bucket(service: str) -> str:
    """A bucket that holds one call, so back-to-back calls are a full gap apart
    (the buckets in rate_limiter.py hold two to five and so allow a burst)."""
    if service not in GAP_BUCKETED:
        raise UnknownService(f"{service!r} keeps its own bucket in rate_limiter.py")
    name = f"calls_{service}"
    gap = limits_for(service).gap_seconds
    rate_limiter.BUCKETS[name] = rate_limiter.Bucket(name, rate=1.0 / gap, capacity=1, reserve=0)
    return name


def try_gap(redis_url: Optional[str], service: str) -> float:
    """Non-blocking. 0.0 when a call may go now, else seconds until the gap has passed."""
    return rate_limiter.try_acquire(redis_url, _gap_bucket(service), lane=rate_limiter.Lane.INTERACTIVE)


def wait_for_gap(redis_url: Optional[str], service: str, *, timeout: float = 60.0) -> None:
    rate_limiter.acquire(redis_url, _gap_bucket(service), lane=rate_limiter.Lane.INTERACTIVE, timeout=timeout)


# ── Visibility ───────────────────────────────────────────────────────────────

def usage(redis_url: Optional[str], *, now: Optional[float] = None) -> list[dict]:
    """Per service: calls today, the day cap and a state of ok, slowed or paused."""
    now = now if now is not None else time.time()
    rows = []
    for service in SERVICES:
        day_cap = limits_for(service).day_cap
        count = calls_today(redis_url, service, now=now)
        until = paused_until(redis_url, service, now=now)
        if until is not None:
            state = "paused"
        elif count is not None and count >= SLOWED_SHARE * day_cap:
            state = "slowed"
        else:
            state = "ok"
        rows.append({
            "service": service, "calls_today": count, "day_cap": day_cap,
            "state": state, "paused_until": until,
        })
    return rows
