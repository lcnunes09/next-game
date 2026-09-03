"""
Factory for Redis connections used by the API.

Tests set REDIS_URL to redis://invalid-redis:1/0 so the app skips the real
broker; opening a client against that host still triggers slow DNS failures
on some systems (~10s per operation). Short-circuit before from_url in that case.
"""

from __future__ import annotations

from typing import Any

# Every call site passes the same (url, kwargs) signature on every request
# (e.g. rate_limiter.py's hot path), so each call used to build a brand-new,
# never-closed ConnectionPool. Memoize successful clients by (url, kwargs) so
# repeated calls reuse one pool. Failures are deliberately NOT cached — a
# momentarily-unreachable Redis must still be retried on the next call rather
# than being remembered as down for the life of the process.
_CLIENT_CACHE: dict[tuple[str, tuple[tuple[str, Any], ...]], Any] = {}


def safe_redis_from_url(url: str | None, **from_url_kwargs: Any):
    """
    Return a redis.Redis client, or None when Redis is intentionally unreachable
    (pytest / local no-Redis setups using the invalid-redis sentinel).
    """
    if not url or "invalid-redis" in url:
        return None

    cache_key = (url, tuple(sorted(from_url_kwargs.items())))
    cached = _CLIENT_CACHE.get(cache_key)
    if cached is not None:
        return cached

    import redis

    kwargs: dict[str, Any] = {
        "socket_connect_timeout": 1,
        "socket_timeout": 2,
    }
    kwargs.update(from_url_kwargs)
    try:
        client = redis.from_url(url, **kwargs)
    except Exception:
        return None
    _CLIENT_CACHE[cache_key] = client
    return client
