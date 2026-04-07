"""
Factory for Redis connections used by the API.

Tests set REDIS_URL to redis://invalid-redis:1/0 so the app skips the real
broker; opening a client against that host still triggers slow DNS failures
on some systems (~10s per operation). Short-circuit before from_url in that case.
"""

from __future__ import annotations

from typing import Any


def safe_redis_from_url(url: str | None, **from_url_kwargs: Any):
    """
    Return a redis.Redis client, or None when Redis is intentionally unreachable
    (pytest / local no-Redis setups using the invalid-redis sentinel).
    """
    if not url or "invalid-redis" in url:
        return None
    import redis

    kwargs: dict[str, Any] = {
        "socket_connect_timeout": 1,
        "socket_timeout": 2,
    }
    kwargs.update(from_url_kwargs)
    try:
        return redis.from_url(url, **kwargs)
    except Exception:
        return None
