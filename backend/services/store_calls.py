"""
Steam storefront, SteamSpy and Steam review requests under the shared call rules.

The storefront search and app details (store.steampowered.com) and the review pages share the
`steam_store` service, and steamspy.com is `steamspy`; both are free public endpoints used beyond what their owners
document, so they follow the same caps, Retry-After, backoff, rests and breaker as every
other service (specs/platform-call-safety.md). The service's own bucket still paces each
attempt and keeps room for a person waiting, who gets one attempt.

`get` is for the synchronous lookups, which must never turn a failure into "nothing found"
(only a 404 means a missing game; any other refusal is a failure too):
whatever stops a call raises `HeldBack`, a `RateLimitTimeout`, which every caller already
treats as "nothing was attempted, try again later". `get_async` leaves a failed call to its
caller as `CallFailed`.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

import httpx

from config import get_settings
from services import call_guard, call_policy, http_identity
from services.rate_limiter import Lane, acquire, acquire_async

settings = get_settings()

_sleep = time.sleep
_async_sleep = asyncio.sleep


def _attempts(lane: Lane) -> Optional[int]:
    return 1 if lane is Lane.INTERACTIVE else None


def get(service: str, url: str, *, params: dict, lane: Lane, timeout: float, request_timeout: float = 10.0) -> httpx.Response:
    """One synchronous GET. Raises `HeldBack` when a cap, a rest, the breaker or repeated
    failures stop it; any other answer (including a 404) comes back as a response."""
    budget = call_policy.run_budget(settings.redis_url, service)
    try:
        response = call_guard.guarded_call(
            settings.redis_url, budget,
            lambda: httpx.get(url, params=params, headers=http_identity.headers(), timeout=request_timeout),
            auth_statuses=(),
            retry_on=(httpx.TransportError,),
            sleep=lambda seconds: _sleep(seconds),
            pace=lambda: acquire(settings.redis_url, service, lane=lane, timeout=timeout),
            attempts=_attempts(lane),
        )
    except call_policy.CallBlocked as blocked:
        raise call_policy.HeldBack(blocked) from None
    except call_guard.CallFailed:
        raise call_policy.HeldBack(call_policy.CallBlocked(service, call_policy.FAILED)) from None
    if 400 <= response.status_code < 500 and response.status_code != 404:
        # A refusal (a block, a bad request) is not "no such game"; only a 404 is.
        raise call_policy.HeldBack(call_policy.CallBlocked(service, call_policy.FAILED))
    return response


async def get_async(
    service: str, url: str, *, params: dict, client: httpx.AsyncClient, lane: Lane
) -> httpx.Response:
    """One asynchronous GET on an open client. Raises `HeldBack` for a cap, a rest, the
    breaker or repeated slow-downs, and `CallFailed` when server errors or dropped
    connections use up the attempts."""
    budget = call_policy.run_budget(settings.redis_url, service)
    try:
        return await call_guard.guarded_call_async(
            settings.redis_url, budget,
            lambda: client.get(url, params=params, headers=http_identity.headers()),
            auth_statuses=(),
            retry_on=(httpx.TransportError,),
            sleep=lambda seconds: _async_sleep(seconds),
            pace=lambda: acquire_async(settings.redis_url, service, lane=lane),
            attempts=_attempts(lane),
        )
    except call_policy.CallBlocked as blocked:
        raise call_policy.HeldBack(blocked) from None
