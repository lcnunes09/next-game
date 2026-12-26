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
import contextvars
import logging
import secrets
import time

from services import call_guard, call_policy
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


#: The allowance of the PSN run in progress. A run starts with `new_run()`.
_RUN: contextvars.ContextVar = contextvars.ContextVar("psn_call_budget", default=None)


def new_run(redis_url: str) -> call_policy.CallBudget:
    """Start a run's allowance (the per-sync cap counts from here)."""
    budget = call_policy.CallBudget(redis_url, "psn")
    _RUN.set(budget)
    return budget


#: Set while a person links an account: that one sign-in check is counted but not refused
#: by the caps or rests, so a rest after a slow-down never makes linking fail.
_LINKING: contextvars.ContextVar = contextvars.ContextVar("psn_linking", default=False)


class linking:
    """`with psn_rate_limit.linking():` around the sign-in check of a link."""

    def __enter__(self):
        self._token = _LINKING.set(True)

    def __exit__(self, *exc):
        _LINKING.reset(self._token)
        return False


def before_request(redis_url: str, ceiling: int = CEILING):
    """
    Every PSN request asks here first: the 15-minute budget, then the shared rules
    (day and sync caps, rests, breaker). Raises before anything is sent.
    """
    if _LINKING.get():
        return None
    enforce_budget(redis_url, 1, ceiling=ceiling)
    budget = _RUN.get() or new_run(redis_url)
    return call_guard.begin_call(redis_url, budget)


def after_request(redis_url: str, guard, exc: BaseException | None = None) -> None:
    """Count the request in both windows, and feed a slow-down or outage into the shared rest rules."""
    record(redis_url, 1)  # counts even a failed attempt — it still reached Sony's server
    if guard is None:  # linking: counted above, not part of the rules' streak
        call_policy.record_call(redis_url, "psn")
        return
    call_guard.end_call(guard, *_failure_of(exc))


def _failure_of(exc: BaseException | None):
    if exc is None:
        return (None, None)
    import requests
    from psnawp_api.core import psnawp_exceptions as px

    if isinstance(exc, px.PSNAWPTooManyRequestsError):
        return (call_guard.THROTTLED_KIND, 429)
    if isinstance(exc, px.PSNAWPServerError):
        return (call_guard.SERVER_KIND, None)
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return (call_guard.TIMEOUT_KIND, None)
    return (None, None)  # a rejected sign-in or a bad answer is not a slow-down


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
        guard = before_request(redis_url, ceiling)
        try:
            result = original(self, *args, **kwargs)
        except BaseException as exc:
            after_request(redis_url, guard, exc)
            raise
        after_request(redis_url, guard)
        return result

    setattr(guarded, _HOOK_MARKER, True)
    RequestBuilder.request = guarded
