"""
A PSN request budget that survives across separate task executions.

Checked directly against PSNAWP's own source during the phase-00 spike: it
does throttle its own requests (1 per 3s, ≈300/15min via `pyrate_limiter`), and
that enforcement is real — `try_acquire()` genuinely blocks rather than just
counting. But it names its own tracking file with the current process id and
a timestamp (`psnawp-{pid}/psnawp_limiter_{time()}.sqlite`), so a fresh
`PSNAWP(npsso)` construction starts that counter at zero every time. A Celery
task builds a fresh client on every run, the same way the spike's separate
`docker run` invocations did — so PSNAWP's own limiter protects pace within
one sync, but gives zero protection against a sequence of syncs adding up to
too much.

Backed by Redis rather than the spike's JSON file, since a Celery task and the
FastAPI process are separate processes that need to share one count, and
Redis is already the durable, cross-process store this app uses elsewhere.

Fails CLOSED, not open, when Redis is unreachable: with no persistent tracking
there is no way to know the real count, and letting requests through anyway
would silently drop the one guarantee this module exists to provide. The
account has no fallback if this is ever wrong — the safe failure mode is
"PSN sync doesn't work right now", not "PSN sync works without a budget".
"""
import logging
import secrets
import time

from services.redis_client import safe_redis_from_url

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 15 * 60

#: Self-imposed, well under Sony's own ~300/15min — the margin is deliberate.
CEILING = 100

_KEY = "psn:request_log"

#: Marker so install_hook() is idempotent — patching an already-patched method
#: would double-count every real request instead of refusing to re-wrap it.
_HOOK_MARKER = "_psn_rate_limit_hook_installed"


class PSNRateLimitExceeded(RuntimeError):
    """Would exceed the self-imposed request budget — refused before sending."""


class PSNRateLimitUnavailable(RuntimeError):
    """Redis isn't reachable, so there's no way to enforce the budget at all."""


def _client(redis_url: str):
    client = safe_redis_from_url(redis_url)
    if client is None:
        raise PSNRateLimitUnavailable(
            "Redis is unreachable — refusing to make a PSN request with no way "
            "to track the rate-limit budget. This fails closed on purpose."
        )
    return client


def requests_in_window(redis_url: str) -> int:
    client = _client(redis_url)
    now = time.time()
    client.zremrangebyscore(_KEY, 0, now - WINDOW_SECONDS)
    return client.zcard(_KEY)


def enforce_budget(redis_url: str, about_to_make: int, ceiling: int = CEILING) -> None:
    """Hard stop, not a warning — raises before a single request goes out."""
    client = _client(redis_url)
    now = time.time()
    client.zremrangebyscore(_KEY, 0, now - WINDOW_SECONDS)
    current = client.zcard(_KEY)
    projected = current + about_to_make
    if projected > ceiling:
        oldest = client.zrange(_KEY, 0, 0, withscores=True)
        oldest_score = oldest[0][1] if oldest else now
        wait_seconds = max(0, WINDOW_SECONDS - (now - oldest_score))
        raise PSNRateLimitExceeded(
            f"{current} requests already made in the last {WINDOW_SECONDS // 60} "
            f"minutes; {about_to_make} more would make {projected}, over the "
            f"self-imposed ceiling of {ceiling}. Wait ~{int(wait_seconds)}s and try again."
        )


def record(redis_url: str, count: int) -> None:
    """Call only for requests that actually went out — one entry each."""
    client = _client(redis_url)
    now = time.time()
    # ZADD needs unique members; two requests in the same instant would
    # otherwise collide and only count once.
    mapping = {f"{now}:{secrets.token_hex(4)}": now for _ in range(count)}
    if mapping:
        client.zadd(_KEY, mapping)


def install_hook(redis_url: str, ceiling: int = CEILING) -> None:
    """
    Enforce the budget at the one real chokepoint, not at each call site.

    `title_stats(limit=5)` might be one HTTP request or several internally —
    that's an assumption about the library's internals, not a verified fact.
    `RequestBuilder.request()` is confirmed from source as the single method
    every actual outgoing HTTP call passes through, regardless of how many
    high-level library methods triggered it.
    """
    from psnawp_api.core.request_builder import RequestBuilder

    if getattr(RequestBuilder.request, _HOOK_MARKER, False):
        return  # already patched — wrapping it again would double-count

    original = RequestBuilder.request

    def guarded(self, *args, **kwargs):
        enforce_budget(redis_url, 1, ceiling=ceiling)
        try:
            return original(self, *args, **kwargs)
        finally:
            record(redis_url, 1)  # counts even a failed attempt — it still reached Sony's server

    setattr(guarded, _HOOK_MARKER, True)
    RequestBuilder.request = guarded
