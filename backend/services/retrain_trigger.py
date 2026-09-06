"""
Fires a real retrain once enough live feedback/interaction signal has
accumulated since the last one, instead of only ever waiting for the
weekly cron (`retrain-models-weekly`). That cron stays the floor/fallback
regardless — this is strictly "fire earlier when there's real signal to
learn from," not a replacement for it.

Two independent counters (feedback, interaction) with their own
thresholds — either crossing its own threshold fires a retrain and resets
ONLY that counter, so a burst of interactions doesn't silently swallow a
slower-building feedback count (or vice versa) by resetting it too.

Redis-backed for the same cross-process reason `services/rate_limiter.py`'s
token buckets are: `give_feedback` runs in the FastAPI process, the
retrain itself runs in a Celery worker — a Python-global counter in one
process is invisible to the other, and to any other worker/API replica.

Fails degraded, not closed: if Redis is unreachable, increments are
no-ops and the trigger simply never fires early — the weekly cron is
still there regardless. The increment+threshold-check+reset is one
atomic Lua script for the same reason `rate_limiter.py`'s is: two
concurrent callers must not both read "count is now over threshold" and
both fire (and both reset) — only the call that atomically crosses the
line does.
"""
from __future__ import annotations

import logging
from typing import Optional

from services.redis_client import safe_redis_from_url

logger = logging.getLogger(__name__)

#: Deliberately conservative given this app's near-zero baseline of real
#: feedback/interaction signal at the time this was tuned — easy to tune
#: down once real usage volume is known. "Whichever crosses first" fires.
FEEDBACK_THRESHOLD = 20
INTERACTION_THRESHOLD = 100

#: 30 days: long enough that a slow trickle of real usage across several
#: sessions still eventually crosses the threshold instead of the counter
#: expiring back to 0 between them, but not so long that a count from a
#: long-dormant account lingers forever.
_COUNTER_TTL_SECONDS = 30 * 24 * 60 * 60

_LUA_INCR_AND_CHECK = """
local key = KEYS[1]
local incr_by = tonumber(ARGV[1])
local threshold = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])

local count = redis.call('INCRBY', key, incr_by)
redis.call('EXPIRE', key, ttl)
if count >= threshold then
    redis.call('SET', key, 0)
    redis.call('EXPIRE', key, ttl)
    return "1"
end
return "0"
"""


def _key(name: str) -> str:
    return f"retrain_trigger:{name}"


def _incr_and_check(redis_url: Optional[str], name: str, threshold: int) -> bool:
    client = safe_redis_from_url(redis_url) if redis_url else None
    if client is None:
        return False
    result = client.eval(_LUA_INCR_AND_CHECK, 1, _key(name), 1, threshold, _COUNTER_TTL_SECONDS)
    return int(result) >= 1


def record_feedback(redis_url: Optional[str]) -> bool:
    """Call once per RecommendationFeedback write. Returns True exactly on
    the call that crosses the feedback threshold — the caller should fire
    retrain_models_task.delay() when this returns True."""
    return _incr_and_check(redis_url, "feedback", FEEDBACK_THRESHOLD)


def record_interaction(redis_url: Optional[str]) -> bool:
    """Call once per real RecommendationInteracted write. Returns True
    exactly on the call that crosses the interaction threshold — the
    caller should fire retrain_models_task.delay() when this returns True."""
    return _incr_and_check(redis_url, "interaction", INTERACTION_THRESHOLD)


def reset(redis_url: Optional[str]) -> None:
    """Ops/tests only — drop both counters so they start at 0 again."""
    client = safe_redis_from_url(redis_url) if redis_url else None
    if client is not None:
        client.delete(_key("feedback"), _key("interaction"))
