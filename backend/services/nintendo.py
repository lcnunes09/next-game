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

Every real network call is rate-limited through the shared
`services.rate_limiter` "nintendo_moon" bucket — unlike PlayStation's
PSNAWP, there is no third-party SDK with its own client-reset limiter to
fight, since this module talks to Nintendo's servers directly.
"""
import base64
import hashlib
import json
import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from config import get_settings
from services import sync_messages
from services.rate_limiter import Lane, acquire

logger = logging.getLogger(__name__)
settings = get_settings()

#: The Parental Controls Android app's own public client id — not a secret,
#: the same value for every user, exactly like every real Nintendo app ships
#: a fixed, public client id (confirmed in nxapi's moon.ts as ZNMA_CLIENT_ID).
CLIENT_ID = "54789befb391a838"
REDIRECT_URI = f"npf{CLIENT_ID}://auth"
NA_API_BASE = "https://accounts.nintendo.com/connect/1.0.0"
NA_ACCOUNT_API_BASE = "https://api.accounts.nintendo.com/2.0.0"
MOON_API_BASE = "https://api-lp1.pctl.srv.nintendo.net/moon"

SCOPE = (
    "openid user user.mii moonUser:administration moonDevice:create "
    "moonOwnedDevice:administration moonParentalControlSetting "
    "moonParentalControlSetting:update moonParentalControlSettingState "
    "moonPairingState moonSmartDevice:administration moonDailySummary "
    "moonMonthlySummary"
)

_MOON_HEADERS = {
    "X-Moon-App-Id": "com.nintendo.znma",
    "X-Moon-Os": "ANDROID",
    "X-Moon-Os-Version": "26",
    "X-Moon-TimeZone": "UTC",
    "X-Moon-Os-Language": "en-GB",
    "X-Moon-App-Language": "en-GB",
    "X-Moon-App-Display-Version": "1.17.0",
    "X-Moon-App-Internal-Version": "261",
    "User-Agent": "moon_ANDROID/1.17.0 (com.nintendo.znma; build:261; ANDROID 26)",
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
}


class NintendoAuthenticationError(RuntimeError):
    """The pasted redirect, session_token, or session_token exchange didn't
    work — expired, revoked, malformed, or the wrong `state`."""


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


def parse_redirect(pasted: str) -> tuple[str, str]:
    """(session_token_code, state) out of the URL the user pasted back.

    The browser lands on `npf<client_id>://auth?session_token_code=...&
    state=...` (or, depending on the browser, the same pair as a URL
    fragment rather than a query string) and fails to open it — there is no
    handler registered for a scheme only Nintendo's own native apps claim.
    Both shapes are checked since nothing about which one a given browser
    surfaces has been confirmed yet (see specs/nintendo-switch-sync.md's
    open questions).
    """
    pasted = pasted.strip()
    parsed = urlparse(pasted)
    query = parse_qs(parsed.query)
    if not query.get("session_token_code") and parsed.fragment:
        query = parse_qs(parsed.fragment)

    code = (query.get("session_token_code") or [None])[0]
    state = (query.get("state") or [None])[0]
    if not code or not state:
        raise NintendoAuthenticationError(
            "That doesn't look like the link Nintendo sent you back to — "
            "make sure you copied the whole address, including everything "
            "after the '?'."
        )
    return code, state


def exchange_session_token_code(
    code: str, verifier: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0
) -> tuple[str, Optional[datetime]]:
    """POST the authorization code + PKCE verifier for a long-lived
    session_token. Returns (session_token, expires_at) — expires_at is read
    from the token's own unverified JWT `exp` claim, informational only:
    the real check on every later call is Nintendo's own 401, not this
    locally-read value. Interactive by default: this is the link-time
    exchange, run while the user is waiting on the request."""
    acquire(settings.redis_url, "nintendo_moon", lane=lane, timeout=timeout)
    try:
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
    except httpx.HTTPError as exc:
        raise NintendoAuthenticationError(
            "That Nintendo link didn't work — it may already be used or "
            "expired. Start the link again and paste the new redirect."
        ) from exc

    data = response.json()
    session_token = data.get("session_token")
    if not session_token:
        raise NintendoAuthenticationError("Nintendo didn't return a session token.")
    return session_token, _jwt_expiry(session_token)


def _mint_access_token(session_token: str, *, lane: Lane, timeout: float) -> str:
    """A fresh 15-minute access_token from the long-lived session_token —
    minted at the start of every sync, never persisted itself (unlike
    session_token, which is what api/platforms.py stores as oauth_token)."""
    acquire(settings.redis_url, "nintendo_moon", lane=lane, timeout=timeout)
    try:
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
    except httpx.HTTPError as exc:
        raise NintendoAuthenticationError(sync_messages.SWITCH_LINK_STOPPED) from exc

    access_token = response.json().get("access_token")
    if not access_token:
        raise NintendoAuthenticationError("Nintendo didn't return an access token.")
    return access_token


def fetch_identity(
    access_token: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0
) -> dict:
    """The Nintendo Account id (naId) + nickname — fetched once, at link
    time. Later syncs reuse the stored naId (PlatformAccount.platform_user_id)
    rather than re-fetching it."""
    acquire(settings.redis_url, "nintendo_moon", lane=lane, timeout=timeout)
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
    data = response.json()
    return {"na_id": data.get("id"), "nickname": data.get("nickname")}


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
    session_token, expires_at = exchange_session_token_code(code, verifier)
    access_token = _mint_access_token(session_token, lane=Lane.INTERACTIVE, timeout=30.0)
    identity = fetch_identity(access_token)
    return {"session_token": session_token, "expires_at": expires_at, **identity}


def _moon_get(access_token: str, path: str, *, lane: Lane, timeout: float) -> dict:
    acquire(settings.redis_url, "nintendo_moon", lane=lane, timeout=timeout)
    response = httpx.get(
        f"{MOON_API_BASE}{path}",
        headers={**_MOON_HEADERS, "Authorization": f"Bearer {access_token}"},
        timeout=15,
    )
    response.raise_for_status()
    return response.json()


def fetch_library(
    session_token: str, na_id: str, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> dict:
    """
    session_token -> fresh access_token -> paired devices -> daily summaries
    per device -> aggregated NintendoTitle list, summed across every paired
    device and every device player (no signal yet distinguishes "the linked
    account's own player" from a shared console's other profiles — see
    specs/nintendo-switch-sync.md's open questions; summing is the safer
    default, only over-counting on a genuinely shared console).

    An empty `devices` list is a real, distinct outcome — it means pairing
    was never completed, not that authentication failed — the caller
    should say so, not treat it as an error. Background by default: this
    is the per-sync call, run from a Celery task, not while a user waits.
    """
    access_token = _mint_access_token(session_token, lane=lane, timeout=timeout)
    devices = _moon_get(
        access_token, f"/v1/users/{na_id}/devices", lane=lane, timeout=timeout
    ).get("items") or []

    titles: dict[str, NintendoTitle] = {}
    for device in devices:
        device_id = device.get("deviceId")
        if not device_id:
            continue
        summaries = _moon_get(
            access_token, f"/v1/devices/{device_id}/daily_summaries", lane=lane, timeout=timeout
        ).get("items") or []
        _accumulate(titles, summaries)

    return {"titles": list(titles.values()), "device_count": len(devices)}


def _accumulate(titles: dict[str, NintendoTitle], daily_summaries: list[dict]) -> None:
    for day in daily_summaries:
        played_date = _parse_date(day.get("date"))
        meta_by_id = {
            app.get("applicationId"): app
            for app in (day.get("playedApps") or [])
            if app.get("applicationId")
        }
        for player in day.get("devicePlayers") or []:
            for app in player.get("playedApps") or []:
                app_id = app.get("applicationId")
                if not app_id:
                    continue
                minutes = app.get("playingTime") or 0
                title = titles.setdefault(app_id, NintendoTitle(application_id=app_id))
                title.playtime_minutes = (title.playtime_minutes or 0) + minutes
                if minutes > 0 and played_date and played_date.date() not in title.play_dates:
                    title.play_dates.append(played_date.date())
                    title.play_dates.sort()

                meta = meta_by_id.get(app_id)
                if meta:
                    title.name = title.name or meta.get("title")
                    image = meta.get("imageUri") or {}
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
