"""
Reading a Nintendo Switch library, via the Parental Controls ("Moon") API.

Nintendo offers no consumer OAuth registration and no official API at all —
unlike Xbox, there is no app-registration flow; unlike PlayStation, there is
still a real (if unofficial) OAuth2 + PKCE authorization flow. The one
genuinely awkward part is the redirect target: Nintendo's own apps register
a custom URL scheme (`npf<client_id>://auth`) that only a native app can
receive, so a web backend cannot complete the round trip on its own. The
user completes the login in their browser, the browser then fails to open
that scheme, and the user copies the resulting URL and pastes it in — the
same class of manual step PlayStation's npsso paste already requires, just
a URL to parse instead of a raw cookie value.

Two separate unofficial Nintendo APIs exist community-wide: Coral (the NSO
app — friends, presence, needs a fragile third-party-hosted "f-parameter"
anti-bot service) and Moon (the Parental Controls app — device pairing,
daily/monthly play activity). This module only ever talks to Moon — it
needs no f-parameter step at all, confirmed against samuelthomas2774/nxapi's
own source (a 614-star, actively-maintained reference client): its
`loginWithSessionToken` calls only the plain Nintendo Account token exchange,
never the f-parameter generator Coral requires.

A device only appears under an account after the user has, at some point,
physically paired their Switch console to that Nintendo Account through the
official Parental Controls mobile app (a QR code on the console, a 6-digit
link code in the app) — a real, one-time prerequisite this module cannot
perform on anyone's behalf. `fetch_library` returning zero devices is not
an authentication failure; the caller should say so distinctly.

The Switch has no achievement/trophy system at all, ever (true for Switch 2
too) — `NintendoTitle` carries no achievement/points fields, the same way a
Steam title with no achievement data already flows through this app.

Every real network call goes through `_call`: a 9 second gap between calls,
the shared per-sync and per-day caps, rests after repeated slow-downs and the
circuit breaker (services/call_policy.py, services/call_guard.py). Unlike
PlayStation's PSNAWP there is no third-party SDK to fight, since this module
talks to Nintendo's servers directly. Linking an account is counted but not
refused by the caps or rests (specs/platform-call-safety.md).
"""
import base64
import contextvars
import hashlib
import json
import logging
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from config import get_settings
from services import call_guard, call_policy, sync_messages
from services.rate_limiter import Lane, RateLimitTimeout

logger = logging.getLogger(__name__)
settings = get_settings()

#: The Parental Controls Android app's own public client id — not a secret,
#: the same value for every user, exactly like every real Nintendo app ships
#: a fixed, public client id (confirmed in nxapi's moon.ts as ZNMA_CLIENT_ID).
CLIENT_ID = "54789befb391a838"
REDIRECT_URI = f"npf{CLIENT_ID}://auth"
NA_API_BASE = "https://accounts.nintendo.com/connect/1.0.0"
NA_ACCOUNT_API_BASE = "https://api.accounts.nintendo.com/2.0.0"
MOON_API_BASE = "https://app.lp1.znma.srv.nintendo.net"
#: The Parental Controls app moved from `api-lp1.pctl.srv.nintendo.net/moon/v1`
#: to these paths; the account is identified by the token, not by the address.
OWNED_DEVICES_PATH = "/v3/actions/user/fetchOwnedDevices"
DAILY_SUMMARIES_PATH = "/v2/actions/playSummary/fetchDailySummaries"

#: The Parental Controls app version the requests present themselves as.
#: This route only answers a caller that looks like the official app, so its
#: User-Agent is the app's own string and is the one exception to the shared
#: descriptive one (services/http_identity.py).
#: Nintendo raises the minimum and answers "400 update_required" when this is
#: too old (seen Nov-Dec 2026). To update: read the current values in
#: pynintendoparental's const.py (MOBILE_APP_VERSION / MOBILE_APP_BUILD,
#: github.com/pantherale0/pynintendoparental), set both here, and run the
#: Nintendo tests. They were 2.7.0 / 740 on 2026-12-24. Do not copy from
#: nxapi: it still uses 1.17.0 and the retired paths.
MOON_APP_DISPLAY_VERSION = "2.7.0"
MOON_APP_BUILD = "740"
MOON_OS = "ANDROID"
MOON_OS_VERSION = "34"
MOON_DEVICE_MODEL = "Pixel 4 XL"

SCOPE = (
    "openid user user.mii moonUser:administration moonDevice:create "
    "moonOwnedDevice:administration moonParentalControlSetting "
    "moonParentalControlSetting:update moonParentalControlSettingState "
    "moonPairingState moonSmartDevice:administration moonDailySummary "
    "moonMonthlySummary"
)

_MOON_HEADERS = {
    "X-Moon-App-Id": "com.nintendo.znma",
    "X-Moon-Os": MOON_OS,
    "X-Moon-Os-Version": MOON_OS_VERSION,
    "X-Moon-Model": MOON_DEVICE_MODEL,
    "X-Moon-TimeZone": "UTC",
    "X-Moon-Os-Language": "en-GB",
    "X-Moon-App-Language": "en-GB",
    "X-Moon-App-Display-Version": MOON_APP_DISPLAY_VERSION,
    "X-Moon-App-Internal-Version": MOON_APP_BUILD,
    "User-Agent": (
        f"moon_{MOON_OS}/{MOON_APP_DISPLAY_VERSION} "
        f"(com.nintendo.znma; build:{MOON_APP_BUILD}; {MOON_OS} {MOON_OS_VERSION})"
    ),
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
}

SWITCH_REQUEST_REJECTED = (
    "Nintendo turned down the request. This usually means Nintendo changed "
    "its Parental Controls service and NextGame needs an update. Nothing is "
    "wrong with your account or link — try again after the next update."
)
SWITCH_NOTHING_FOUND = (
    "Nintendo said it found nothing for this account. Either no Switch console "
    "is paired yet (pair it with the Nintendo Switch Parental Controls app, "
    "then sync again), or Nintendo changed its service and NextGame needs an "
    "update."
)
SWITCH_REFUSED_UNEXPLAINED = (
    "Nintendo refused the request without saying why. Try again later; if it "
    "keeps happening, NextGame may need an update."
)
SWITCH_REPLY_UNEXPECTED = (
    "Nintendo's reply looked different than expected, so nothing was imported. "
    "NextGame may need an update."
)
SWITCH_UNREACHABLE = (
    "Nintendo could not be reached just now. Try the sync again in a moment."
)


class NintendoRequestRejectedError(RuntimeError):
    """Nintendo answered a library request with a refusal or an outage. The
    message is already plain language; it never carries the address, status
    text or account id."""


class NintendoAuthenticationError(RuntimeError):
    """The pasted redirect, session_token, or session_token exchange didn't
    work — expired, revoked, malformed, or the wrong `state`."""


class NintendoUnexpectedError(RuntimeError):
    """A link step failed in a way we did not foresee. Carries the step's name
    only: the original message can hold the pasted code, so it is dropped."""

    def __init__(self, step: str):
        super().__init__(f"unexpected failure in the {step} step")
        self.step = step


@dataclass
class NintendoTitle:
    """One Switch title, normalised into the shape user_game_sources expects.

    No achievement/points fields exist — the platform has none, ever.
    """

    application_id: str
    name: Optional[str] = None
    image_url: Optional[str] = None
    playtime_minutes: Optional[int] = None
    last_played: Optional[datetime] = None
    #: Days with minutes played, oldest first, without the minutes
    #: (specs/playtime-snapshots.md). The sync sums minutes but keeps the days.
    play_dates: list = field(default_factory=list)


def generate_pkce() -> tuple[str, str]:
    """(verifier, challenge) for the authorization request.

    The verifier is server-generated via urlsafe base64, so it is dot-free
    by construction (charset A-Za-z0-9-_) — RFC 7636 permits '.' in a
    caller-supplied verifier, but ours never produces one, which is what
    lets api/platforms.py's signed state token safely use '.' as its own
    field separator.
    """
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    return verifier, challenge


def authorization_url(challenge: str, state: str) -> str:
    """Where to send the user's browser to authorise NextGame against their
    Nintendo Account. `state` is echoed back verbatim in the resulting
    (failed) redirect the user pastes back in — see api/platforms.py."""
    params = {
        "state": state,
        "redirect_uri": REDIRECT_URI,
        "client_id": CLIENT_ID,
        "scope": SCOPE,
        "response_type": "session_token_code",
        "session_token_code_challenge": challenge,
        "session_token_code_challenge_method": "S256",
        "theme": "login_form",
    }
    return f"{NA_API_BASE}/authorize?{urlencode(params)}"


#: Shown when the pasted text is the sign-in page's own address (https://...)
#: rather than the redirect link behind the red button.
PASTED_PAGE_ADDRESS = (
    "That's the address of the Nintendo sign-in page, not the link behind the "
    "red button. Right-click the red button on that page, choose Copy link, "
    "and paste that here."
)
LINK_NOT_RECOGNISED = (
    "That doesn't look like the link behind the red button — it should start "
    "with npf and contain session_token_code. Right-click the button, choose "
    "Copy link, and paste the whole thing."
)
LINK_MISSING_CODE = (
    "That link is missing the sign-in code. Copy the whole address, including "
    "everything after the '#' or '?'."
)
LINK_DECLINED = (
    "Nintendo reported that the sign-in was cancelled or refused. Start the "
    "link again and choose the red button."
)
LINK_USED_OR_EXPIRED = (
    "Nintendo rejected that link — it was already used or has expired. Start "
    "the link again and paste the new one."
)
LINK_UNREACHABLE = (
    "Nintendo could not be reached just now. Try again in a moment, and if "
    "it still fails, start the link again to get a new one."
)
LINK_UNREADABLE_REPLY = (
    "Nintendo sent back a reply we couldn't read. That link is now used up — "
    "start the link again."
)
LINK_QUEUE_BUSY_CODE_SPENT = (
    "Nintendo requests were busy partway through, and that link is now used "
    "up. Start the link again."
)
LINK_IDENTITY_FAILED = (
    "Nintendo accepted the sign-in but would not share the account details. "
    "That link is now used up — start the link again."
)


def _clean_pasted(pasted: str) -> str:
    """Strip what copying leaves around the link: whitespace, quotes or angle
    brackets, and HTML-escaped ampersands. Never logged."""
    cleaned = "".join(pasted.split())  # a wrapped paste may contain newlines
    cleaned = cleaned.strip("\"'<>`")
    return cleaned.replace("&amp;", "&")


def parse_redirect(pasted: str) -> tuple[str, str]:
    """(session_token_code, state) out of the URL the user pasted back.

    The browser lands on `npf<client_id>://auth#session_token_code=...&
    state=...` (Nintendo uses a fragment; a query string is accepted too)
    and fails to open it — there is no handler registered for a scheme only
    Nintendo's own native apps claim. The red button's own link has the same
    shape, so copying it works as well.

    Every failure says which mistake it was, because the cause differs: the
    sign-in page's address pasted by mistake, a link of the wrong shape, or
    a link cut short. The pasted text itself is never echoed or logged — it
    acts like a temporary sign-in.
    """
    cleaned = _clean_pasted(pasted)
    if not cleaned:
        raise NintendoAuthenticationError(LINK_NOT_RECOGNISED)

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() in ("http", "https"):
        raise NintendoAuthenticationError(PASTED_PAGE_ADDRESS)

    query = parse_qs(parsed.query)
    fragment = parse_qs(parsed.fragment)
    values = {**query, **fragment}
    code = (values.get("session_token_code") or [None])[0]
    state = (values.get("state") or [None])[0]

    if not code and values.get("error"):
        raise NintendoAuthenticationError(LINK_DECLINED)
    if not code and not state:
        raise NintendoAuthenticationError(LINK_NOT_RECOGNISED)
    if not code or not state:
        raise NintendoAuthenticationError(LINK_MISSING_CODE)
    return code, state


def _json_or_unreadable(response: httpx.Response) -> dict:
    """The reply's JSON object, or a plain-language error when Nintendo sent
    something else (a maintenance page, an empty body)."""
    try:
        data = response.json()
    except ValueError as exc:
        logger.warning("Nintendo reply was not JSON (HTTP %s)", response.status_code)
        raise NintendoAuthenticationError(LINK_UNREADABLE_REPLY) from exc
    if not isinstance(data, dict):
        raise NintendoAuthenticationError(LINK_UNREADABLE_REPLY)
    return data


#: The allowance of the Nintendo run in progress; a run starts with `new_run()`.
_RUN: contextvars.ContextVar = contextvars.ContextVar("nintendo_call_budget", default=None)


def new_run() -> call_policy.CallBudget:
    budget = call_policy.CallBudget(settings.redis_url, "nintendo")
    _RUN.set(budget)
    return budget


def _blocked_message(reason: str) -> str:
    if reason in (call_policy.SYNC_CAP, call_policy.DAILY_CAP):
        return sync_messages.SWITCH_LIMIT_REACHED
    if reason == call_policy.REDIS_UNAVAILABLE:
        return sync_messages.SWITCH_BUDGET_UNAVAILABLE
    if reason == call_policy.BREAKER_OPEN:
        return SWITCH_UNREACHABLE
    return sync_messages.SWITCH_THROTTLED


class _Seen:
    """What a caller learned from the answer, when it is not an exception."""

    status: Optional[int] = 200


@contextmanager
def _call(*, timeout: float, linking: bool = False):
    """
    Wrap one real request in the shared rules.

    Before it: the caps, rests and breaker (a stop becomes a plain-language
    NintendoRequestRejectedError, never a sign-in failure) and the 9 second gap.
    After it: the request is counted, and a 429, server error or dropped
    connection feeds the streak and rest steps. A linking request is counted
    only.
    """
    redis_url = settings.redis_url
    guard = None
    if not linking:
        try:
            guard = call_guard.begin_call(redis_url, _RUN.get() or new_run())
        except call_policy.CallBlocked as exc:
            raise NintendoRequestRejectedError(_blocked_message(exc.reason)) from None
        try:
            call_policy.wait_for_gap(redis_url, "nintendo", timeout=timeout)
        except RateLimitTimeout:
            # Nothing was sent, so nothing is counted; the wait for the gap ran out.
            raise NintendoRequestRejectedError(sync_messages.SWITCH_THROTTLED) from None
    seen = _Seen()
    try:
        yield seen
    except httpx.HTTPStatusError as exc:
        _finish(guard, exc.response.status_code)
        raise
    except httpx.TransportError:
        _finish(guard, None, transport=True)
        raise
    except BaseException:
        _finish(guard, seen.status)
        raise
    else:
        _finish(guard, seen.status)


def _finish(guard, status: Optional[int], *, transport: bool = False) -> None:
    if guard is None:
        call_policy.record_call(settings.redis_url, "nintendo")
        return
    kind = None
    if transport:
        kind = call_guard.TIMEOUT_KIND
    elif status == 429:
        kind = call_guard.THROTTLED_KIND
    elif status is not None and status >= 500:
        kind = call_guard.SERVER_KIND
    call_guard.end_call(guard, kind, status if kind else None)


def exchange_session_token_code(
    code: str, verifier: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0,
    linking: bool = False,
) -> tuple[str, Optional[datetime]]:
    """POST the authorization code + PKCE verifier for a long-lived
    session_token. Returns (session_token, expires_at) — expires_at is read
    from the token's own unverified JWT `exp` claim, informational only:
    the real check on every later call is Nintendo's own 401, not this
    locally-read value. Interactive by default: this is the link-time
    exchange, run while the user is waiting on the request."""
    try:
        with _call(timeout=timeout, linking=linking):
            response = httpx.post(
                f"{NA_API_BASE}/api/session_token",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "User-Agent": "NASDKAPI; Android",
                },
                data={
                    "client_id": CLIENT_ID,
                    "session_token_code": code,
                    "session_token_code_verifier": verifier,
                },
                timeout=15,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        # The status code only — the response body and the code itself are
        # credentials-adjacent and stay out of the logs.
        logger.warning("Nintendo session_token exchange refused: HTTP %s", exc.response.status_code)
        if exc.response.status_code >= 500 or exc.response.status_code in (408, 429):
            raise NintendoAuthenticationError(LINK_UNREACHABLE) from exc
        raise NintendoAuthenticationError(LINK_USED_OR_EXPIRED) from exc
    except httpx.HTTPError as exc:
        logger.warning("Nintendo session_token exchange failed: %s", type(exc).__name__)
        raise NintendoAuthenticationError(LINK_UNREACHABLE) from exc

    data = _json_or_unreadable(response)
    session_token = data.get("session_token")
    if not session_token:
        raise NintendoAuthenticationError("Nintendo didn't return a session token.")
    return session_token, _jwt_expiry(session_token)


def _mint_access_token(
    session_token: str, *, lane: Lane, timeout: float, return_moon_token: bool = False,
    linking: bool = False,
) -> str:
    """A fresh 15-minute token from the long-lived session_token — the
    access_token, or (return_moon_token) the id_token the Parental Controls
    service expects as its bearer, falling back to the access_token —
    minted at the start of every sync, never persisted itself (unlike
    session_token, which is what api/platforms.py stores as oauth_token)."""
    try:
        with _call(timeout=timeout, linking=linking):
            response = httpx.post(
                f"{NA_API_BASE}/api/token",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 8.0.0)",
                },
                json={
                    "client_id": CLIENT_ID,
                    "session_token": session_token,
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer-session-token",
                },
                timeout=15,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        logger.warning("Nintendo token request refused: HTTP %s", status)
        if status == 429 or status >= 500 or status == 408:
            # A slow-down or an outage says nothing about the sign-in.
            message = sync_messages.SWITCH_THROTTLED if status == 429 else SWITCH_UNREACHABLE
            if linking:
                raise NintendoAuthenticationError(LINK_UNREACHABLE) from None
            raise NintendoRequestRejectedError(message) from None
        raise NintendoAuthenticationError(sync_messages.SWITCH_LINK_STOPPED) from exc
    except httpx.TransportError as exc:
        logger.warning("Nintendo token request failed: %s", type(exc).__name__)
        if linking:
            raise NintendoAuthenticationError(LINK_UNREACHABLE) from exc
        raise NintendoRequestRejectedError(SWITCH_UNREACHABLE) from None
    except httpx.HTTPError as exc:
        raise NintendoAuthenticationError(sync_messages.SWITCH_LINK_STOPPED) from exc

    data = _json_or_unreadable(response)
    access_token = data.get("access_token")
    if not access_token:
        raise NintendoAuthenticationError("Nintendo didn't return an access token.")
    return access_token if not return_moon_token else (data.get("id_token") or access_token)


def fetch_identity(
    access_token: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0, linking: bool = False
) -> dict:
    """The Nintendo Account id (naId) + nickname — fetched once, at link
    time. Later syncs reuse the stored naId (PlatformAccount.platform_user_id)
    rather than re-fetching it."""
    with _call(timeout=timeout, linking=linking):
        response = httpx.get(
            f"{NA_ACCOUNT_API_BASE}/users/me",
            headers={
                "Accept-Language": "en-GB",
                "User-Agent": "NASDKAPI; Android",
                "Accept": "application/json",
                "Authorization": f"Bearer {access_token}",
            },
            timeout=15,
        )
        response.raise_for_status()
    data = _json_or_unreadable(response)
    na_id = data.get("id")
    if not na_id:
        raise NintendoAuthenticationError(LINK_IDENTITY_FAILED)
    return {"na_id": na_id, "nickname": data.get("nickname")}


def _link_step(name: str, fn, *args, code_spent: bool = True, **kwargs):
    """Run one link step so a failure says which step it was.

    Expected failures pass through unchanged. A wait for a request slot that
    times out after the first step comes after the code was spent, so it says
    to start over. Anything else is logged by step name and exception type
    only (the message can carry the code) and re-raised without it."""
    try:
        return fn(*args, **kwargs)
    except (NintendoAuthenticationError, httpx.HTTPError):
        raise
    except RateLimitTimeout as exc:
        if not code_spent:
            raise  # nothing spent yet: the endpoint says to retry the same link
        logger.warning("Nintendo link step=%s waited too long for a slot", name)
        raise NintendoAuthenticationError(LINK_QUEUE_BUSY_CODE_SPENT) from exc
    except Exception as exc:
        logger.error("Nintendo link failed unexpectedly: step=%s type=%s", name, type(exc).__name__)
        raise NintendoUnexpectedError(name) from None


def link_account(code: str, verifier: str) -> dict:
    """
    The whole link-time exchange in one call: authorization code -> a
    long-lived session_token -> a fresh access_token -> that account's
    identity. Mirrors `psn.exchange_npsso`'s shape — one cohesive
    "validate and identify" operation for api/platforms.py to call,
    rather than orchestrating the individual exchange steps itself.

    Returns `{"session_token", "expires_at", "na_id", "nickname"}` — the
    caller stores `session_token` as PlatformAccount.oauth_token, exactly
    like PlayStation's npsso is what survives past its own link request.
    """
    session_token, expires_at = _link_step(
        "exchange", exchange_session_token_code, code, verifier, code_spent=False, linking=True
    )
    access_token = _link_step(
        "mint", _mint_access_token, session_token, lane=Lane.INTERACTIVE, timeout=30.0, linking=True
    )
    try:
        identity = _link_step("identity", fetch_identity, access_token, linking=True)
    except httpx.HTTPError as exc:
        # The code is single-use and already spent here, so say to start over.
        logger.warning("Nintendo identity fetch failed: %s", type(exc).__name__)
        raise NintendoAuthenticationError(LINK_IDENTITY_FAILED) from exc
    return {"session_token": session_token, "expires_at": expires_at, **identity}


def _moon_get(
    token: str, path: str, *, lane: Lane, timeout: float, params: Optional[dict] = None
) -> dict:
    """GET one Parental Controls path. A refusal becomes a plain-language
    error: nothing from the HTTP error text (address, ids) reaches the user."""
    try:
        with _call(timeout=timeout):
            response = httpx.get(
                f"{MOON_API_BASE}{path}",
                params=params,
                headers={**_MOON_HEADERS, "Authorization": f"Bearer {token}"},
                timeout=15,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        logger.warning("Nintendo Moon request refused: HTTP %s on %s", status, path)
        if status in (401, 403):
            raise NintendoAuthenticationError(sync_messages.SWITCH_LINK_STOPPED) from None
        if status == 404:
            raise NintendoRequestRejectedError(SWITCH_NOTHING_FOUND) from None
        if status == 429:
            raise NintendoRequestRejectedError(sync_messages.SWITCH_THROTTLED) from None
        if status >= 500 or status == 408:
            raise NintendoRequestRejectedError(SWITCH_UNREACHABLE) from None
        code = _error_code(exc.response)
        if code:
            logger.warning("Nintendo Moon refusal code: %s", code)
        if status == 400 and code != "update_required":
            raise NintendoRequestRejectedError(SWITCH_REFUSED_UNEXPLAINED) from None
        raise NintendoRequestRejectedError(SWITCH_REQUEST_REJECTED) from None
    except httpx.HTTPError as exc:
        logger.warning("Nintendo Moon request failed: %s", type(exc).__name__)
        raise NintendoRequestRejectedError(SWITCH_UNREACHABLE) from None
    return _json_or_unreadable(response)


@dataclass(frozen=True)
class MoonReply:
    """What Nintendo answered, for the history probe: the HTTP status (None
    when no answer came at all) and the JSON body of a good answer. Never
    holds the address, headers or an error body."""

    status: Optional[int]
    body: Optional[dict] = None


def mint_moon_token(session_token: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 60.0) -> str:
    """A fresh Parental Controls bearer token from the saved session token.
    For callers outside this module (the history probe); never persisted."""
    new_run()
    return _mint_access_token(session_token, lane=lane, timeout=timeout, return_moon_token=True)


def probe_get(
    token: str, path: str, params: Optional[dict] = None, *,
    lane: Lane = Lane.INTERACTIVE, timeout: float = 60.0,
) -> MoonReply:
    """GET one Parental Controls path and return the status instead of
    raising, so a diagnostic can tell 200, empty, 404 and other refusals
    apart. Read-only; a failed or unreadable reply carries no body. Only the
    status is logged."""
    try:
        with _call(timeout=timeout) as seen:
            response = httpx.get(
                f"{MOON_API_BASE}{path}",
                params=params,
                headers={**_MOON_HEADERS, "Authorization": f"Bearer {token}"},
                timeout=15,
            )
            seen.status = response.status_code
    except (RateLimitTimeout, NintendoRequestRejectedError):
        logger.warning("Nintendo probe was held back by the request limits")
        return MoonReply(status=None)
    except httpx.HTTPError as exc:
        logger.warning("Nintendo probe request failed: %s", type(exc).__name__)
        return MoonReply(status=None)
    if response.status_code != 200:
        return MoonReply(status=response.status_code)
    try:
        body = response.json()
    except ValueError:
        return MoonReply(status=200)
    return MoonReply(status=200, body=body if isinstance(body, dict) else None)


def _error_code(response: httpx.Response) -> Optional[str]:
    """Nintendo's `errorCode` from a refusal body, short and safe to log; the
    rest of the body is never read out."""
    try:
        code = response.json().get("errorCode")
    except (ValueError, AttributeError):
        return None
    return code[:40] if isinstance(code, str) else None


def _expect_list(reply: dict, key: str) -> list:
    """The list under `key`, or an error when the reply lacks it — otherwise a
    renamed key would look like an empty library. Logs the key names only."""
    value = reply.get(key)
    if not isinstance(value, list):
        logger.warning(
            "Nintendo Moon reply lacks %r; it has keys %s", key, sorted(map(str, reply))[:10]
        )
        raise NintendoRequestRejectedError(SWITCH_REPLY_UNEXPECTED)
    return value


def fetch_library(
    session_token: str, na_id: str, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> dict:
    """
    session_token -> fresh token -> owned devices -> daily summaries per
    device -> aggregated NintendoTitle list, summed across every paired
    device and every device player (no signal yet distinguishes "the linked
    account's own player" from a shared console's other profiles — see
    specs/nintendo-switch-sync.md's open questions; summing is the safer
    default, only over-counting on a genuinely shared console).

    `na_id` is kept for callers but no longer sent: the token identifies the
    account, so the id never appears in an address or a log.

    An empty `devices` list is a real, distinct outcome — it means pairing
    was never completed, not that authentication failed — the caller
    should say so, not treat it as an error. Background by default: this
    is the per-sync call, run from a Celery task, not while a user waits.
    """
    new_run()
    token = _mint_access_token(session_token, lane=lane, timeout=timeout, return_moon_token=True)
    devices = _expect_list(_moon_get(token, OWNED_DEVICES_PATH, lane=lane, timeout=timeout), "ownedDevices")

    titles: dict[str, NintendoTitle] = {}
    for device in devices:
        device_id = device.get("deviceId")
        if not device_id:
            continue
        reply = _moon_get(
            token, DAILY_SUMMARIES_PATH, lane=lane, timeout=timeout, params={"deviceId": device_id}
        )
        _accumulate(titles, _expect_list(reply, "dailySummaries"))

    return {"titles": list(titles.values()), "device_count": len(devices)}


def _accumulate(titles: dict[str, NintendoTitle], daily_summaries: list[dict]) -> None:
    for day in daily_summaries:
        played_date = _parse_date(day.get("date"))
        for player in day.get("players") or []:
            for game in player.get("playedGames") or []:
                meta = game.get("meta") or {}
                app_id = meta.get("applicationId")
                if not app_id:
                    continue
                minutes = game.get("playingTime") or 0
                title = titles.setdefault(app_id, NintendoTitle(application_id=app_id))
                title.playtime_minutes = (title.playtime_minutes or 0) + minutes
                if minutes > 0 and played_date and played_date.date() not in title.play_dates:
                    title.play_dates.append(played_date.date())
                    title.play_dates.sort()

                title.name = title.name or meta.get("title")
                image = meta.get("imageUri") or {}
                if isinstance(image, str):
                    image = {"large": image}
                title.image_url = title.image_url or image.get("large") or image.get("medium")
                if played_date and (title.last_played is None or played_date > title.last_played):
                    title.last_played = played_date


def _parse_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _jwt_expiry(token: str) -> Optional[datetime]:
    """The `exp` claim off a JWT, read without signature verification —
    informational only, never used to make an authorization decision."""
    try:
        payload_b64 = token.split(".")[1]
        padding = "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + padding))
        exp = payload.get("exp")
        return datetime.fromtimestamp(exp, tz=timezone.utc) if exp else None
    except (IndexError, ValueError, TypeError):
        return None
