"""
Who is calling.

Identity used to come from the URL: every route took a {steam_id} path
parameter, and the Next.js proxy forwarded whatever the browser asked for. Two
problems with that. It bakes Steam into the shape of the API, which breaks the
moment someone links Xbox without owning a Steam account; and the caller chose
their own identity, so the proxy would happily attach the API secret to a
request for somebody else's library.

Identity now arrives in headers set by the proxy from the signed session, and
routes resolve it through platform_accounts.
"""
import logging

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

import platforms
from database import get_db
from models import User
from services import sync_state

logger = logging.getLogger(__name__)

PLATFORM_HEADER = "X-NextGame-Platform"
PLATFORM_USER_HEADER = "X-NextGame-Platform-User-Id"


def current_user(
    db: Session = Depends(get_db),
    x_nextgame_platform: str = Header(default=platforms.STEAM),
    x_nextgame_platform_user_id: str | None = Header(default=None),
) -> User:
    """
    The signed-in user, resolved from the identity headers the proxy sets.

    The account row is created on first contact when it does not exist yet: a
    session is valid from the moment someone signs in, which is before their
    first library sync has had a chance to run.
    """
    platform = (x_nextgame_platform or platforms.STEAM).strip().lower()
    platform_user_id = (x_nextgame_platform_user_id or "").strip()

    if not platform_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Missing {PLATFORM_USER_HEADER} header",
        )
    if not platforms.is_valid(platform):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown platform {platform!r}",
        )

    # Nearly every request is from someone already known: one read, and no
    # write transaction or refresh to pay for on each call.
    user = sync_state.find_user_for_identity(db, platform, platform_user_id)
    if user is not None:
        return user

    user = sync_state.user_for_identity(db, platform, platform_user_id)
    db.commit()
    db.refresh(user)
    return user


def current_steam_id(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> str:
    """
    The caller's Steam id, for routes that genuinely talk to Steam.

    Read from the linked Steam account. Anything merely user-scoped should
    depend on `current_user` and key off user.id, which keeps working for an
    account with no Steam profile at all.
    """
    steam_id = sync_state.steam_id_for(db, user)
    if not steam_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account has no linked Steam profile",
        )
    return steam_id
