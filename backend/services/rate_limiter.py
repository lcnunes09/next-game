"""
A request budget shared across every process that calls an external API.

IGDB, HowLongToBeat, Steam's Web API, and Steam's store/SteamSpy endpoints each have a real
(or assumed) rate limit, but nothing enforced it across processes: the
FastAPI backend and each Celery worker child are separate processes, and a
Python-global throttle in one of them does nothing to slow the others down.
Two uncoordinated in-process throttles hitting the same host independently is
the direct cause of the 429s `steam_reviews.py` already has backoff code for.

Backed by Redis for the same reason `psn_rate_limit.py` is: a Celery task and
the FastAPI process need to share one number, and Redis is already the
durable, cross-process store this app uses elsewhere. Unlike that module,
this one fails *degraded*, not closed — these are free, public, read-only
endpoints, so "Redis is down, fall back to per-process spacing" is an
acceptable failure mode; "nothing enriches until Redis comes back" is not.

Each external host gets one token bucket (not one per feature — SteamSpy and
Steam's storesearch/reviews endpoints share a host and must share a budget,
or two independent limiters race against the same real limit). Two lanes
control how far a caller may drain a bucket, not which bucket it draws from:
`INTERACTIVE` may drain to zero; `BACKGROUND` may only drain to the bucket's
`reserve` floor. This is a burst limit on background traffic, not a
throughput cut — a token background takes refills at the same `rate` either
way, so background keeps its full sustained rate even while interactive
requests are also happening. The floor just guarantees that an interactive
request finds a token within `reserve / rate` seconds worst case, instead of
queueing behind however deep a background burst happens to be.

The refill/consume check runs as one Lua script so read-refill-write is
atomic across processes — two racing callers must not both see the same
"there's a token" snapshot. Two easy-to-miss traps: Redis truncates a Lua
number to an integer on return, so the script returns `tostring(wait)` —
without that, any sub-second wait rounds to 0 and the caller busy-loops.
And the script uses the caller's own `time.time()`, not `redis.call('TIME')`
— every process shares one Docker host clock, so this is a documented
assumption, not a bug.
"""
from __future__ import annotations

import asyncio
import enum
import logging
import math
import threading
import time
from dataclasses import dataclass
from typing import Optional

from services.redis_client import safe_redis_from_url

logger = logging.getLogger(__name__)


class Lane(str, enum.Enum):
    INTERACTIVE = "interactive"  # may drain a bucket to zero
    BACKGROUND = "background"    # may only drain a bucket down to its reserve


@dataclass(frozen=True)
class Bucket:
    name: str
    rate: float      # tokens/sec sustained refill
    capacity: float  # max tokens (largest burst)
    reserve: float   # floor BACKGROUND must leave behind


#: Documented limits: IGDB 4 req/s (3.5 keeps every 1s window under it);
#: Steam Web API 100,000 calls/day per key. The rest are conservative
#: numbers; see specs/enrichment-rate-limiting.md for each one's basis.
BUCKETS: dict[str, Bucket] = {
    "igdb": Bucket("igdb", rate=3.5, capacity=4, reserve=1),
    "hltb": Bucket("hltb", rate=0.5, capacity=2, reserve=1),
    # store.steampowered.com: ~200 req / 5 min is the commonly cited limit;
    # 0.6/s is 180.
    "steam_store": Bucket("steam_store", rate=0.6, capacity=2, reserve=1),
    "steamspy": Bucket("steamspy", rate=1.0, capacity=2, reserve=1),
    # api.steampowered.com — every per-user and per-game Web API call,
    # including the library sync's one GetPlayerAchievements per owned game.
    # 1.0/s sustained all day is 86,400, under the 100,000/day key quota.
    # The reserve of 2 covers an opened game's achievement detail (unlocks +
    # schema) without waiting behind a running sync.
    "steam_web": Bucket("steam_web", rate=1.0, capacity=5, reserve=2),
    # Protects the single local Ollama process /chat and /mood both call —
    # a shared resource limit, not a per-user quota. Both routes only ever
    # acquire at Lane.INTERACTIVE, so reserve is never actually tested.
    "ollama": Bucket("ollama", rate=0.5, capacity=2, reserve=1),
    # Nintendo's Parental Controls (Moon) API is unofficial with no published
    # rate limit — by analogy to psn_rate_limit.py's own self-imposed ceiling
    # (100 req/15min ≈ 0.11 req/s), the only other precedent this app has for
    # "unofficial API, no documented limit". Unlike PSN, there is no
    # third-party SDK with its own client-reset limiter to fight, so a plain
    # shared bucket (not a dedicated fail-closed module) is sufficient here.
    "nintendo_moon": Bucket("nintendo_moon", rate=0.11, capacity=2, reserve=1),
}


class RateLimitTimeout(RuntimeError):
    """No token became available within the caller's timeout."""


class UnknownBucket(KeyError):
    pass


_LUA_ACQUIRE = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2])
local floor = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])
local now = tonumber(ARGV[5])
local ttl = tonumber(ARGV[6])

local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])

if tokens == nil then
    tokens = capacity
    ts = now
end

local elapsed = now - ts
if elapsed > 0 then
    tokens = math.min(capacity, tokens + elapsed * rate)
    ts = now
end

if tokens - cost >= floor - 0.000000001 then
    tokens = tokens - cost
    redis.call('HMSET', key, 'tokens', tostring(tokens), 'ts', tostring(ts))
    redis.call('EXPIRE', key, ttl)
    return "0"
end

-- Not persisted: the refill is purely a function of elapsed time since the
-- last *successful* write, so leaving `tokens`/`ts` untouched on a refused
-- attempt loses nothing and avoids drift from repeated failed checks.
local needed = (floor + cost) - tokens
return tostring(needed / rate)
"""

#: Forces a bucket into debt so every process backs off together after a
#: real 429 — not just the caller that saw it. Debt (a negative token count)
#: is intentional: the refill math has no lower clamp, only the upper
#: `capacity` clamp, so this decays back to usable over roughly `seconds`.
_LUA_PENALIZE = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local seconds = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])

redis.call('HMSET', key, 'tokens', tostring(-(rate * seconds)), 'ts', tostring(now))
redis.call('EXPIRE', key, ttl)
return "0"
"""


def _bucket(name: str) -> Bucket:
    try:
        return BUCKETS[name]
    except KeyError:
        raise UnknownBucket(f"no rate-limit bucket named {name!r}") from None


def _key(name: str) -> str:
    return f"ratelimit:{name}"


def _ttl(bucket: Bucket) -> int:
    """Seconds a bucket's key lives untouched. Whole seconds, rounded up:
    Redis's EXPIRE rejects a fraction (a 0.11/s bucket worked out to 181.8)."""
    return max(60, math.ceil(bucket.capacity / bucket.rate * 10))


def _floor(bucket: Bucket, lane: Lane) -> float:
    return 0.0 if lane is Lane.INTERACTIVE else bucket.reserve


# ── local fallback (Redis unreachable) ──────────────────────────────────

_local_lock = threading.Lock()
_local_last_acquire: dict[str, float] = {}


def _local_try_acquire(bucket: Bucket, cost: float) -> float:
    """
    Per-process spacing throttle — the degraded fallback when Redis is
    unreachable. No lane distinction: with no shared state there is no
    meaningful "reserve" to protect, so every caller is spaced evenly at
    `1/rate` per unit cost. This is a generalized version of the in-process
    throttle `game_features.py` used before this module existed.
    """
    with _local_lock:
        now = time.time()
        last = _local_last_acquire.get(bucket.name)
        min_gap = cost / bucket.rate
        if last is None or now - last >= min_gap - 1e-9:  # float-imprecision tolerance
            _local_last_acquire[bucket.name] = now
            return 0.0
        wait = min_gap - (now - last)
        # Reserve the slot now so concurrent local callers queue behind each
        # other instead of all waking up and racing for the same gap.
        _local_last_acquire[bucket.name] = last + min_gap
        return wait


# ── core ─────────────────────────────────────────────────────────────────

def try_acquire(
    redis_url: Optional[str],
    bucket: str,
    *,
    lane: Lane = Lane.BACKGROUND,
    cost: float = 1.0,
) -> float:
    """Non-blocking. Returns 0.0 on success, else seconds until a token frees up."""
    b = _bucket(bucket)
    client = safe_redis_from_url(redis_url) if redis_url else None
    if client is None:
        return _local_try_acquire(b, cost)

    now = time.time()
    result = client.eval(
        _LUA_ACQUIRE, 1, _key(bucket),
        b.rate, b.capacity, _floor(b, lane), cost, now, _ttl(b),
    )
    wait = float(result)
    return max(0.0, wait)


def acquire(
    redis_url: Optional[str],
    bucket: str,
    *,
    lane: Lane = Lane.BACKGROUND,
    timeout: float = 30.0,
    cost: float = 1.0,
) -> None:
    """Block (via `time.sleep`) until a token is available, or raise on timeout."""
    deadline = time.time() + timeout
    while True:
        wait = try_acquire(redis_url, bucket, lane=lane, cost=cost)
        if wait <= 0:
            return
        remaining = deadline - time.time()
        if remaining <= 0:
            raise RateLimitTimeout(
                f"no token from bucket {bucket!r} (lane={lane.value}) within {timeout}s"
            )
        time.sleep(min(wait, remaining))


async def acquire_async(
    redis_url: Optional[str],
    bucket: str,
    *,
    lane: Lane = Lane.BACKGROUND,
    timeout: float = 30.0,
    cost: float = 1.0,
) -> None:
    """
    `asyncio`-native version of `acquire()` — required at any chokepoint
    called from an `async def` FastAPI handler. Using the blocking `acquire()`
    there would stall the whole event loop for every request, not just the
    one waiting on a token.
    """
    deadline = time.time() + timeout
    while True:
        wait = await asyncio.to_thread(try_acquire, redis_url, bucket, lane=lane, cost=cost)
        if wait <= 0:
            return
        remaining = deadline - time.time()
        if remaining <= 0:
            raise RateLimitTimeout(
                f"no token from bucket {bucket!r} (lane={lane.value}) within {timeout}s"
            )
        await asyncio.sleep(min(wait, remaining))


def penalize(redis_url: Optional[str], bucket: str, seconds: float) -> None:
    """
    Drain a bucket into debt after a server 429, so every process backs off —
    not just the caller that saw it. No-ops under the local fallback: with no
    shared state, penalizing one process's local throttle wouldn't slow the
    others down anyway, and the 429 itself already means that process is
    about to hit its own spacing gap regardless.
    """
    b = _bucket(bucket)
    client = safe_redis_from_url(redis_url) if redis_url else None
    if client is None:
        return
    now = time.time()
    client.eval(_LUA_PENALIZE, 1, _key(bucket), b.rate, seconds, now, _ttl(b))


def reset(redis_url: Optional[str], bucket: str) -> None:
    """Ops/tests only — drop a bucket's state so it starts full again."""
    _bucket(bucket)  # validates the name
    client = safe_redis_from_url(redis_url) if redis_url else None
    if client is not None:
        client.delete(_key(bucket))
    with _local_lock:
        _local_last_acquire.pop(bucket, None)
