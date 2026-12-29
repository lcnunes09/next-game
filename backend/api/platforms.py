"""
Linking and unlinking platform accounts.

Steam is linked implicitly by signing in. Xbox and PlayStation are not: both
need per-user authorisation, and the resulting credential has to live
somewhere a later sync can reach it. But the two differ in how that
authorisation actually starts — Xbox redirects the user's browser to
Microsoft and comes back via a signed `state`; PlayStation has no OAuth
authorization URL at all, so the user pastes an npsso value directly into a
form, which this API exchanges immediately.

`sync` / `sync-status` / `unlink` don't care which of the two they're
operating on — they're generalised to `/api/platforms/{platform}/...` rather
than duplicated per platform, the way `/xbox/sync` and a hypothetical
`/playstation/sync` would otherwise drift the moment one got a bugfix the
other didn't. Only the link-initiation step stays platform-specific, because
that's the one part that genuinely differs.
"""
import base64
import hashlib
import hmac
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

import platforms
import subscriptions
from api.deps import current_user
from config import get_settings
from database import get_db
from models import User
from models import PlatformAccount, UserGame, UserGameSource
from services.rate_limiter import RateLimitTimeout
from services import call_policy, nintendo, play_changes, ps_plus_sync, psn, sync_messages, sync_state, token_crypto, xbox

router = APIRouter()

#: The OAuth callback cannot sit behind the API key: Microsoft redirects the
#: user's *browser* to it, and a browser has no key to send. It is mounted
#: separately, and protects itself with a signed state parameter instead.
public_router = APIRouter()

logger = logging.getLogger(__name__)
settings = get_settings()

#: How long a link attempt stays valid. Long enough to sign in to Microsoft,
#: short enough that a leaked URL is not useful later.
STATE_TTL = timedelta(minutes=15)

#: Platforms reachable through the generalised sync/sync-status/unlink routes.
#: Steam is deliberately excluded — it has no PlatformAccount-based OAuth
#: token, its sync lives entirely in api/library.py, and it's linked by
#: signing in rather than by anything this router does.
_TOKEN_LINKED_PLATFORMS = (platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH)


def _encode_origin(origin: str) -> str:
    """URL-safe text for an origin, with no dots so it cannot upset the state's own separators."""
    return base64.urlsafe_b64encode(origin.encode()).decode().rstrip("=")


def _decode_origin(text: str) -> Optional[str]:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return None


_ORIGIN_SHAPE = re.compile(r"^(https?)://([a-z0-9.-]+|\[[0-9a-f:]+\])(:[0-9]{1,5})?$")


def safe_return_origin(candidate: Optional[str]) -> Optional[str]:
    """
    The browser address to send the user back to, or None when it cannot be trusted.

    The session cookie belongs to the exact address the user typed, so the
    callback must return them there, not to a fixed address. But an address
    taken from the request is only used if, once normalised (lower case, no
    trailing slash), it exactly equals one the app is known to be served on
    (`Settings.allowed_app_origins`). Exact comparison, never a prefix or
    suffix test, which is how look-alikes such as `localhost.evil.com` get
    through. Anything else returns None and the caller uses the default.
    """
    if not candidate:
        return None
    normalised = candidate.strip().rstrip("/").lower()
    if _ORIGIN_SHAPE.match(normalised) and normalised in settings.allowed_app_origins():
        return normalised
    # Say why the user lands on the default address, with the host only (never
    # the whole value) and cut short, since it came from a request.
    host = normalised.split("://", 1)[-1].split("/", 1)[0][:60]
    logger.warning(
        "Xbox return address not in the allowed list (host %r); using the default address. "
        "If you use LAN access, run: next-game lan on <address>",
        host,
    )
    return None


def _mac(payload: str) -> str:
    return hmac.new(settings.api_secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def _sign_state(user_id: int, return_to: Optional[str] = None) -> str:
    """
    A tamper-proof "who started this link, and from where" token.

    The callback is public, so a bare user id would let anyone attach their own
    Xbox account to someone else's library by editing the URL. Signed with the
    same secret the backend already trusts, and time-limited. The address the
    user started from is signed in too, but only once it has passed
    `safe_return_origin`. The payload starts with the purpose ("xbox"), so a
    state made for another platform's flow never verifies here.
    """
    expires = int((datetime.now(timezone.utc) + STATE_TTL).timestamp())
    payload = f"xbox.{user_id}.{expires}"
    origin = safe_return_origin(return_to)
    if origin:
        payload = f"{payload}.{_encode_origin(origin)}"
    return f"{payload}.{_mac(payload)}"


def _verify_state(state: str) -> Optional[tuple[int, Optional[str]]]:
    """
    The (user id, return address) a state token vouches for, or None if it is
    bad, expired or made for another purpose. The address is checked against
    the allowed list again here, because the list can change while the user is
    signing in at Microsoft.
    """
    parts = state.split(".")
    if len(parts) not in (4, 5) or parts[0] != "xbox":
        return None
    payload, signature = ".".join(parts[:-1]), parts[-1]
    if not hmac.compare_digest(signature, _mac(payload)):
        return None
    try:
        user_id, expires = int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if expires < datetime.now(timezone.utc).timestamp():
        return None
    origin = safe_return_origin(_decode_origin(parts[3])) if len(parts) == 5 else None
    return user_id, origin


NINTENDO_QUEUE_BUSY = (
    "Nintendo requests are busy right now. Wait a minute and press Link again. "
    "If it still fails, start the link again to get a new one."
)
NINTENDO_LINK_OUR_SIDE = (
    "Something went wrong on our side while linking Nintendo, so the link may "
    "be used up. Start the link again. If it keeps failing, run "
    "`next-game logs backend` and look for \"Nintendo link failed\"."
)
NINTENDO_LINK_SAVE_FAILED = (
    "Nintendo accepted the link, but saving the account failed, so the link "
    "is used up. Start the link again. If it keeps failing, run "
    "`next-game logs backend` and look for \"step=save\"."
)


def _require_token_key() -> None:
    """
    Refuse a link up front when no token encryption key is usable. Checked
    before the sign-in code is exchanged, because those codes are single-use:
    exchanging one and then failing to save it would burn it for nothing.
    """
    try:
        token_crypto.ensure_key()
    except (token_crypto.TokenKeyMissing, token_crypto.TokenKeyInvalid) as exc:
        logger.error("Platform link refused: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The token encryption key is missing or invalid, so the sign-in was not saved. "
                   "Run `next-game key status` and see docs/troubleshooting.md.",
        )


def _require_token_linked_platform(platform: str) -> None:
    if platform not in _TOKEN_LINKED_PLATFORMS:
        raise HTTPException(
            status_code=404,
            detail=f"{platform!r} has no link/sync/unlink flow here.",
        )


def _sync_task_for(platform: str):
    from tasks.sync_tasks import (
        sync_psn_library_task,
        sync_switch_library_task,
        sync_xbox_library_task,
    )

    return {
        platforms.XBOX: sync_xbox_library_task,
        platforms.PLAYSTATION: sync_psn_library_task,
        platforms.SWITCH: sync_switch_library_task,
    }[platform]


def _sign_nintendo_state(user_id: int, verifier: str) -> str:
    """
    Like `_sign_state`, but also carries the PKCE verifier.

    Nintendo's authorization redirect target is a custom app URL scheme no
    server can receive (see services/nintendo.py's module docstring), so
    unlike Xbox there is no callback of our own to hand the verifier back to
    — it has to survive in the one thing that *does* round-trip through the
    user's browser and back into the paste-back form: the `state` value
    Nintendo echoes verbatim. `verifier` is server-generated via
    `nintendo.generate_pkce()`, which is dot-free by construction, so
    `state.split(".")` below reliably yields exactly 4 fields.
    """
    expires = int((datetime.now(timezone.utc) + STATE_TTL).timestamp())
    payload = f"nintendo.{user_id}.{verifier}.{expires}"
    return f"{payload}.{_mac(payload)}"


def _verify_nintendo_state(state: str) -> Optional[tuple[int, str]]:
    """(user_id, verifier) a Nintendo state token vouches for, or None if it
    is bad, tampered with, or expired."""
    parts = state.split(".")
    if len(parts) != 5 or parts[0] != "nintendo":
        return None
    payload, signature = ".".join(parts[:-1]), parts[-1]
    if not hmac.compare_digest(signature, _mac(payload)):
        return None
    try:
        user_id, expires = int(parts[1]), int(parts[3])
    except ValueError:
        return None
    if expires < datetime.now(timezone.utc).timestamp():
        return None
    return user_id, parts[2]


@router.get("")
def list_platforms(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every platform NextGame supports, and whether this user has linked it."""
    linked = {
        a.platform: a
        for a in db.query(PlatformAccount).filter_by(user_id=user.id).all()
    }
    out = []
    for name in platforms.ALL:
        account = linked.get(name)
        # Two separate reasons a platform may be unavailable: no provider
        # written yet, or (Xbox only) no Microsoft app registration.
        # PlayStation needs no app-level config — an npsso is a per-user
        # credential, not something the install as a whole registers.
        available = name in platforms.IMPLEMENTED and (
            name != platforms.XBOX or settings.xbox_configured
        )
        out.append({
            "platform": name,
            "label": platforms.label(name),
            "linked": account is not None,
            "display_name": account.display_name if account else None,
            "last_sync_at": account.last_sync_at.isoformat()
            if account and account.last_sync_at
            else None,
            # An unreadable saved sign-in is a failed sign-in even before any sync has run.
            "sync_outcome": (
                "sign_in_failed"
                if account and account.oauth_token is token_crypto.UNREADABLE
                else account.sync_outcome if account else None
            ),
            "needs_reconnect": bool(account and account.oauth_token is token_crypto.UNREADABLE),
            "sync_last_error": (
                sync_messages.TOKEN_UNREADABLE
                if account and account.oauth_token is token_crypto.UNREADABLE
                else account.sync_last_error if account else None
            ),
            "available": available,
            "unavailable_reason": (
                None if available
                else "not_implemented" if name not in platforms.IMPLEMENTED
                else "not_configured"
            ),
            # Which setting is wrong and how to fix it (never a value). Shown
            # in the row, also for an account that is already linked.
            "unavailable_detail": (
                settings.xbox_config_problem
                if name == platforms.XBOX and name in platforms.IMPLEMENTED and not available
                else None
            ),
        })
    return out


@router.get("/call-usage")
def call_usage(user: User = Depends(current_user)):
    """Today's outbound calls per service against its daily cap (UTC day).

    Counts and fixed state words only, shared by the whole install; see
    specs/platform-call-safety.md. A count that cannot be read is null, never zero.
    """
    now = datetime.now(timezone.utc)
    rows = call_policy.usage(settings.redis_url, now=now.timestamp())
    return {
        "day": now.strftime("%Y-%m-%d"),
        "services": [
            {
                "service": row["service"],
                "label": call_policy.label(row["service"]),
                "calls_today": row["calls_today"],
                "day_cap": row["day_cap"],
                "state": row["state"],
                "paused_until": (
                    datetime.fromtimestamp(row["paused_until"], tz=timezone.utc).isoformat()
                    if row["paused_until"] is not None
                    else None
                ),
            }
            for row in rows
        ],
    }


# ── Xbox — OAuth redirect flow ──────────────────────────────────────────────


@router.get("/xbox/link")
def start_xbox_link(
    return_to: str = Query(default="", description="The app address the user is on, to come back to."),
    user: User = Depends(current_user),
):
    """
    Where to send the user to authorise NextGame.

    The user id rides along in `state` so the callback knows whose account is
    being linked — the callback arrives from Microsoft, not from the app, so it
    carries no session. The address the user is on rides along too, so that
    Microsoft's redirect brings them back to the same address and their
    session cookie is still sent.
    """
    try:
        url = xbox.authorization_url()
    except xbox.XboxNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc))
    return {"authorization_url": f"{url}&state={_sign_state(user.id, return_to)}"}


@public_router.get("/xbox/callback")
async def xbox_callback(
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(default=""),
    error_description: str = Query(default=""),
    db: Session = Depends(get_db),
):
    """
    Where Microsoft sends the user back after they authorise (or refuse).

    Always redirects to the settings page with a result, never renders — the
    user is in a browser mid-flow and wants to end up somewhere useful. That
    is the address they started from (carried in the signed state), because
    their session cookie only goes to that exact address.
    """
    verified = _verify_state(state) if state else None
    default_url = settings.cors_origin_list()[0] if settings.cors_origin_list() else "http://localhost:3000"
    app_url = (verified[1] if verified else None) or default_url
    settings_url = f"{app_url}/settings?tab=platforms"

    if error:
        logger.warning("Xbox link refused: %s (%s)", error, error_description)
        return RedirectResponse(f"{settings_url}&xbox=denied", status_code=302)
    user_id = verified[0] if verified and code else None
    if user_id is None:
        logger.warning("Xbox callback rejected: missing code or bad/expired state")
        return RedirectResponse(f"{settings_url}&xbox=invalid", status_code=302)

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return RedirectResponse(f"{settings_url}&xbox=invalid", status_code=302)

    try:
        token_crypto.ensure_key()
    except (token_crypto.TokenKeyMissing, token_crypto.TokenKeyInvalid) as exc:
        logger.error("Xbox link refused: %s", exc)
        return RedirectResponse(f"{settings_url}&xbox=failed", status_code=302)

    try:
        token, expires_at = await xbox.exchange_code(code)
        profile, token, expires_at = await xbox.fetch_profile(token)
    except xbox.XboxNotConfigured:
        return RedirectResponse(f"{settings_url}&xbox=unavailable", status_code=302)
    except Exception as exc:  # noqa: BLE001 — surface as a UI state, not a 500
        logger.exception("Xbox link failed: %s", exc)
        return RedirectResponse(f"{settings_url}&xbox=failed", status_code=302)

    was_linked = sync_state.get_account(db, user.id, platforms.XBOX) is not None
    account = sync_state.ensure_account(
        db, user, platforms.XBOX, profile["xuid"], display_name=profile.get("gamertag")
    )
    account.oauth_token = token
    account.oauth_expires_at = expires_at
    sync_state.clear_result(account)
    db.commit()

    logger.info("Xbox account linked for user %s (xuid %s)", user.id, profile["xuid"])
    return RedirectResponse(
        f"{settings_url}&xbox={'reconnected' if was_linked else 'linked'}", status_code=302
    )


# ── PlayStation — pasted npsso ───────────────────────────────────────────────


@router.post("/playstation/link")
def link_playstation(
    npsso: str = Body(..., embed=True),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    Exchange a pasted npsso for a working PlayStation link.

    The npsso is the only credential PSNAWP's public API accepts or exposes —
    there is no derived token pair a caller can extract and store instead
    (confirmed against the library's own Authenticator source), so it is what
    gets stored as-is, exactly like Xbox's oauth_token column holds a
    serialised token set. It never touches the client again after this
    request: the browser sends it once, over the same connection every other
    API call already uses, and this is the only place it is read.
    """
    _require_token_key()
    try:
        identity = psn.exchange_npsso(npsso)
    except psn.PSNAuthenticationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except psn.PSNStopped as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    account = sync_state.ensure_account(
        db, user, platforms.PLAYSTATION,
        identity["account_id"] or identity["online_id"] or "unknown",
        display_name=identity.get("online_id"),
    )
    account.oauth_token = npsso
    account.oauth_expires_at = identity.get("expires_at")
    sync_state.clear_result(account)
    db.commit()

    logger.info("PlayStation account linked for user %s (%s)", user.id, identity.get("online_id"))
    return {"status": "linked", "display_name": identity.get("online_id")}


@router.post("/playstation/sync-catalog")
def sync_ps_plus_catalog(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    Sync the linked account's PS Plus catalog — which games it can play
    because of the subscription, not because it owns them.

    Deliberately its own endpoint, not folded into the generalised
    /{platform}/sync below: this is a different kind of sync (catalog
    membership, not library evidence) with a manual-only trigger by design —
    see services/ps_plus_sync.py for why it must never run on a schedule or
    piggyback on library sync. Runs synchronously rather than through Celery:
    a handful of GraphQL calls, done in a couple of seconds, same order of
    magnitude as link_playstation's own synchronous exchange above.
    """
    account = sync_state.get_account(db, user.id, platforms.PLAYSTATION)
    if account is None:
        raise HTTPException(status_code=404, detail="No PlayStation account is linked")
    if not account.oauth_token:
        raise HTTPException(
            status_code=400,
            detail=sync_messages.PSN_AUTH_MISSING,
        )

    try:
        result = ps_plus_sync.sync_catalog(db, account)
    except psn.PSNAuthenticationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except psn.PSNStopped as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    return {"status": "synced", **result}


@router.get("/playstation/catalog-status")
def ps_plus_catalog_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """When the PS Plus catalog was last synced for this account, and how many titles it holds."""
    from models import SubscriptionCatalogEntry

    entries = (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.source == subscriptions.PS_PLUS,
            SubscriptionCatalogEntry.user_id == user.id,
        )
        .all()
    )
    last_synced_at = max((e.last_seen_at for e in entries), default=None)
    return {"game_count": len(entries), "last_synced_at": last_synced_at.isoformat() if last_synced_at else None}


# ── Nintendo Switch — OAuth2 + PKCE, but pasted back like PlayStation ──────
#
# A genuine hybrid of the two patterns above: like Xbox, NextGame builds a
# real authorization URL server-side; like PlayStation, there is no callback
# of our own to receive the result — Nintendo's redirect target is a custom
# app URL scheme (npf<client_id>://auth) only Nintendo's own native apps
# register, so the user's browser fails to open it and they copy the
# resulting URL back in by hand. See services/nintendo.py's module docstring
# for the full flow, and specs/nintendo-switch-sync.md for why.


@router.get("/nintendo/link")
def start_nintendo_link(user: User = Depends(current_user)):
    """
    Where to send the user to authorise NextGame against their Nintendo
    Account, and what they'll need to paste back afterward.

    No XboxNotConfigured-style guard here — Nintendo's client id is public
    and fixed, the same for every install, so there is no per-operator app
    registration step that could be missing.
    """
    verifier, challenge = nintendo.generate_pkce()
    state = _sign_nintendo_state(user.id, verifier)
    return {"authorization_url": nintendo.authorization_url(challenge, state)}


@router.post("/nintendo/link")
def link_nintendo(
    redirect_url: str = Body(..., embed=True),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    Exchange the pasted-back redirect for a working Nintendo Switch link.

    The redirect URL itself is never stored — only the session_token it's
    exchanged for, exactly like PlayStation's npsso is what survives past
    its own link request, not the raw pasted value's original form.
    """
    _require_token_key()
    try:
        code, state = nintendo.parse_redirect(redirect_url)
    except nintendo.NintendoAuthenticationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    verified = _verify_nintendo_state(state)
    if verified is None:
        raise HTTPException(
            status_code=400,
            detail=sync_messages.SWITCH_LINK_EXPIRED,
        )
    state_user_id, verifier = verified
    if state_user_id != user.id:
        raise HTTPException(status_code=400, detail="This Nintendo link belongs to a different session.")

    try:
        identity = nintendo.link_account(code, verifier)
    except nintendo.NintendoAuthenticationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RateLimitTimeout as exc:
        # Our own queue for Nintendo, not Nintendo itself. Raised here only
        # before the code is exchanged (later steps are mapped by the service),
        # so the same link can be tried again.
        logger.warning("Nintendo link waited too long for a request slot: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail=NINTENDO_QUEUE_BUSY)
    except nintendo.NintendoUnexpectedError:
        # Already logged with the step's name by the service.
        raise HTTPException(status_code=502, detail=NINTENDO_LINK_OUR_SIDE)
    except Exception as exc:
        # Anything unforeseen that escaped the steps. Log the type only: the
        # message can carry the pasted code.
        logger.error("Nintendo link failed unexpectedly: step=link type=%s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=NINTENDO_LINK_OUR_SIDE)

    try:
        account = sync_state.ensure_account(
            db, user, platforms.SWITCH,
            identity["na_id"], display_name=identity.get("nickname"),
        )
        account.oauth_token = identity["session_token"]
        account.oauth_expires_at = identity["expires_at"]
        sync_state.clear_result(account)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.error("Nintendo link failed unexpectedly: step=save type=%s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=NINTENDO_LINK_SAVE_FAILED)

    logger.info("Nintendo Switch account linked for user %s (%s)", user.id, identity.get("nickname"))
    return {"status": "linked", "display_name": identity.get("nickname")}


# ── Generalised: sync / sync-status / unlink ────────────────────────────────


@router.post("/{platform}/sync", status_code=202)
def trigger_platform_sync(platform: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Queue a sync of a linked platform's library."""
    _require_token_linked_platform(platform)
    account = sync_state.get_account(db, user.id, platform)
    if account is None:
        raise HTTPException(status_code=404, detail=f"No {platforms.label(platform)} account is linked")
    if not account.oauth_token:
        raise HTTPException(
            status_code=400,
            detail=f"The {platforms.label(platform)} authorisation is missing. Link the account again.",
        )

    now = datetime.now(timezone.utc)
    if account.sync_started_at is not None and not sync_state.is_stale(account, now):
        return {"status": "syncing", "platform": platform}

    # Mark the press as queued before handing it to the worker. A worker may
    # pick the task up seconds later (or not at all, if it is down); without the
    # mark the account reads as idle in between and neither the Settings row nor
    # the Library sources chip would show that the press registered. The mark
    # expires after sync_state.QUEUE_GRACE, so a press no worker ever starts
    # stops looking like a running sync. Only one of two simultaneous presses
    # wins the mark, so only one task is queued.
    if not sync_state.try_queue(db, account, now):
        return {"status": "syncing", "platform": platform}

    try:
        _sync_task_for(platform).delay(user.id)
    except Exception:  # noqa: BLE001 - any broker failure means nothing was queued
        logger.exception("Could not queue the %s sync", platforms.label(platform))
        account.sync_queued_at = None
        db.commit()
        raise HTTPException(
            status_code=503,
            detail="The sync could not be queued. Check that the background worker is running, then try again.",
        )
    return {"status": "syncing", "platform": platform}

    # Claim the sync now, as Steam's route does. A worker may pick the task up
    # seconds later; without the claim the account still reads as idle in the
    # meantime, and neither the Settings row nor the Library sources chip would
    # show that the press did anything. The task knows to treat this claim as
    # its own (claimed=True) instead of skipping as "already in progress".
    account.sync_started_at = now
    sync_state.clear_result(account)
    db.commit()

    try:
        _sync_task_for(platform).delay(user.id, claimed=True)
    except Exception:  # noqa: BLE001 - any broker failure means nothing was queued
        logger.exception("Could not queue the %s sync", platforms.label(platform))
        account.sync_started_at = None
        db.commit()
        raise HTTPException(
            status_code=503,
            detail="The sync could not be queued. Check that the background worker is running, then try again.",
        )
    return {"status": "syncing", "platform": platform}


@router.get("/{platform}/sync-status")
def platform_sync_status(platform: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Whether a sync is running, and what the last one did."""
    _require_token_linked_platform(platform)
    account = sync_state.get_account(db, user.id, platform)
    if account is None:
        return {"status": "not_linked"}

    now = datetime.now(timezone.utc)
    if sync_state.is_stale(account, now):
        account.sync_started_at = None
        db.commit()

    # PSN sync now writes a specific console (ps4/ps5/...) per title, not the
    # generic PLAYSTATION bucket this route is called with — an exact-match
    # filter would undercount every PlayStation library the moment its games
    # sync with real console data. See platforms.PS_CONSOLES' own docstring.
    platform_values = (
        (platforms.PLAYSTATION, *platforms.PS_CONSOLES)
        if platform == platforms.PLAYSTATION
        else (platform,)
    )
    game_count = (
        db.query(UserGameSource)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGame.user_id == user.id, UserGameSource.platform.in_(platform_values))
        .count()
    )
    queued = sync_state.is_queued(account, now) and account.sync_started_at is None
    if account.sync_started_at is not None or queued:
        status_value = "syncing"
    elif account.sync_last_error:
        status_value = "error"
    elif account.last_sync_at:
        status_value = "complete"
    else:
        status_value = "never_synced"

    return {
        "status": status_value,
        "game_count": game_count,
        "last_sync_at": account.last_sync_at.isoformat() if account.last_sync_at else None,
        "error": account.sync_last_error,
        # True while a pressed Sync waits for a worker to start it.
        "queued": queued,
    }


@router.delete("/{platform}", status_code=204)
def unlink_platform(platform: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    Forget a linked platform account.

    The imported games stay: they are part of the user's library and deleting
    them would be a surprise. Only the link and its token go.
    """
    _require_token_linked_platform(platform)
    account = sync_state.get_account(db, user.id, platform)
    if account is None:
        raise HTTPException(status_code=404, detail=f"No {platforms.label(platform)} account is linked")
    db.delete(account)
    # A different account's totals must not read as play against this one's.
    play_changes.forget_platform(db, user, platform)
    db.commit()
    logger.info("%s account unlinked for user %s", platforms.label(platform), user.id)
