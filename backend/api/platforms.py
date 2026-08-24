"""
Linking and unlinking platform accounts.

Steam is linked implicitly by signing in. Xbox is not: it needs the user to
authorise NextGame against their Microsoft account, and the resulting refresh
token has to live somewhere a background sync can reach it.

The OAuth exchange happens here rather than in the Next.js layer so the Xbox
client secret and the refresh token stay on the backend. The browser only ever
sees a redirect.
"""
import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

import platforms
from api.deps import current_user
from config import get_settings
from database import get_db
from models import User
from models import PlatformAccount, UserGame, UserGameSource
from services import sync_state, xbox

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


def _sign_state(user_id: int) -> str:
    """
    A tamper-proof "who started this link" token.

    The callback is public, so a bare user id would let anyone attach their own
    Xbox account to someone else's library by editing the URL. Signed with the
    same secret the backend already trusts, and time-limited.
    """
    expires = int((datetime.now(timezone.utc) + STATE_TTL).timestamp())
    payload = f"{user_id}.{expires}"
    signature = hmac.new(
        settings.api_secret_key.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()[:32]
    return f"{payload}.{signature}"


def _verify_state(state: str) -> Optional[int]:
    """The user id a state token vouches for, or None if it is bad or expired."""
    try:
        user_id_raw, expires_raw, signature = state.split(".")
        payload = f"{user_id_raw}.{expires_raw}"
    except ValueError:
        return None

    expected = hmac.new(
        settings.api_secret_key.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()[:32]
    if not hmac.compare_digest(signature, expected):
        return None
    if int(expires_raw) < datetime.now(timezone.utc).timestamp():
        return None
    return int(user_id_raw)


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
        out.append({
            "platform": name,
            "label": platforms.label(name),
            "linked": account is not None,
            "display_name": account.display_name if account else None,
            "last_sync_at": account.last_sync_at.isoformat()
            if account and account.last_sync_at
            else None,
            "sync_last_error": account.sync_last_error if account else None,
            # Two separate reasons a platform may be unavailable: no provider
            # written yet, or (for Xbox) no Microsoft app registration. The UI
            # should say which rather than offer a button that cannot work.
            "available": name in platforms.IMPLEMENTED
            and (name != platforms.XBOX or settings.xbox_configured),
            "unavailable_reason": (
                None
                if name in platforms.IMPLEMENTED
                and (name != platforms.XBOX or settings.xbox_configured)
                else "not_implemented"
                if name not in platforms.IMPLEMENTED
                else "not_configured"
            ),
        })
    return out


@router.get("/xbox/link")
def start_xbox_link(user: User = Depends(current_user)):
    """
    Where to send the user to authorise NextGame.

    The user id rides along in `state` so the callback knows whose account is
    being linked — the callback arrives from Microsoft, not from the app, so it
    carries no session.
    """
    try:
        url = xbox.authorization_url()
    except xbox.XboxNotConfigured as exc:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc))
    return {"authorization_url": f"{url}&state={_sign_state(user.id)}"}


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
    user is in a browser mid-flow and wants to end up somewhere useful.
    """
    app_url = settings.cors_origin_list()[0] if settings.cors_origin_list() else "http://localhost:3000"
    settings_url = f"{app_url}/settings?tab=platforms"

    if error:
        logger.warning("Xbox link refused: %s (%s)", error, error_description)
        return RedirectResponse(f"{settings_url}&xbox=denied", status_code=302)
    user_id = _verify_state(state) if code and state else None
    if user_id is None:
        logger.warning("Xbox callback rejected: missing code or bad/expired state")
        return RedirectResponse(f"{settings_url}&xbox=invalid", status_code=302)

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return RedirectResponse(f"{settings_url}&xbox=invalid", status_code=302)

    try:
        token, expires_at = await xbox.exchange_code(code)
        profile, token, expires_at = await xbox.fetch_profile(token)
    except xbox.XboxNotConfigured:
        return RedirectResponse(f"{settings_url}&xbox=unavailable", status_code=302)
    except Exception as exc:  # noqa: BLE001 — surface as a UI state, not a 500
        logger.exception("Xbox link failed: %s", exc)
        return RedirectResponse(f"{settings_url}&xbox=failed", status_code=302)

    account = sync_state.ensure_account(
        db, user, platforms.XBOX, profile["xuid"], display_name=profile.get("gamertag")
    )
    account.oauth_token = token
    account.oauth_expires_at = expires_at
    account.sync_last_error = None
    db.commit()

    logger.info("Xbox account linked for user %s (xuid %s)", user.id, profile["xuid"])
    return RedirectResponse(f"{settings_url}&xbox=linked", status_code=302)


@router.post("/xbox/sync", status_code=202)
def trigger_xbox_sync(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Queue a sync of the linked Xbox library."""
    account = sync_state.get_account(db, user.id, platforms.XBOX)
    if account is None:
        raise HTTPException(status_code=404, detail="No Xbox account is linked")
    if not account.oauth_token:
        raise HTTPException(
            status_code=400,
            detail="The Xbox authorisation is missing. Link the account again.",
        )

    from tasks.sync_tasks import sync_xbox_library_task

    sync_xbox_library_task.delay(user.id)
    return {"status": "syncing", "platform": platforms.XBOX}


@router.get("/xbox/sync-status")
def xbox_sync_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Whether a sync is running, and what the last one did."""
    account = sync_state.get_account(db, user.id, platforms.XBOX)
    if account is None:
        return {"status": "not_linked"}

    now = datetime.now(timezone.utc)
    if sync_state.is_stale(account, now):
        account.sync_started_at = None
        db.commit()

    game_count = (
        db.query(UserGameSource)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGame.user_id == user.id, UserGameSource.platform == platforms.XBOX)
        .count()
    )
    if account.sync_started_at is not None:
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
    }


@router.delete("/xbox", status_code=204)
def unlink_xbox(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    Forget the Xbox account.

    The imported games stay: they are part of the user's library and deleting
    them would be a surprise. Only the link and its token go.
    """
    account = sync_state.get_account(db, user.id, platforms.XBOX)
    if account is None:
        raise HTTPException(status_code=404, detail="No Xbox account is linked")
    db.delete(account)
    db.commit()
    logger.info("Xbox account unlinked for user %s", user.id)
