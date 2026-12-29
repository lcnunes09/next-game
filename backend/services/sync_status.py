"""
What the Library page's "Library sources" card shows.

Maps each platform account's sync state to a status, an error code and one next
action, and counts how far the owner's own games have got through details
loading. Everything is scoped to one user; nothing here reads catalogue-wide
totals.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import case, func
from sqlalchemy.orm import Session

import platforms
from models import Game, PlatformAccount, User, UserGame, UserGameSource
from schemas import SyncDetailsRead, SyncSourceRead
from services import sync_messages, sync_state, token_crypto

#: Details are filled by hourly jobs, so a stall is only reported after about
#: two missed runs: pending games with no new details for this long are
#: blocked (an upstream service is rate limiting or down).
DETAILS_BLOCKED_AFTER = timedelta(hours=3)

STEAM_PROFILE_PRIVATE = "steam_profile_private"
STEAM_PROFILE_NOT_FOUND = "steam_profile_not_found"
TOKEN_EXPIRED = "token_expired"
SYNC_FAILED = "sync_failed"
NOT_SYNCED_YET = "not_synced_yet"


def classify_error(error: Optional[str], outcome: Optional[str] = None) -> Optional[str]:
    """The stable error code for a stored sync error: a sign-in the platform rejected is told by the
    stored outcome, never by the message text; the Steam profile cases keep their own messages."""
    if not error:
        return None
    if error == sync_messages.STEAM_PROFILE_PRIVATE:
        return STEAM_PROFILE_PRIVATE
    if error == sync_messages.STEAM_PROFILE_NOT_FOUND:
        return STEAM_PROFILE_NOT_FOUND
    if outcome == sync_state.SIGN_IN_FAILED:
        return TOKEN_EXPIRED
    return SYNC_FAILED


def _action_for(error_code: Optional[str]) -> Optional[str]:
    if error_code is None:
        return None
    return "reconnect" if error_code == TOKEN_EXPIRED else "retry"


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _source_counts(db: Session, user: User) -> dict[str, int]:
    """Games per platform, in one grouped query. PlayStation consoles roll up."""
    rows = (
        db.query(UserGameSource.platform, func.count(UserGameSource.id))
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGame.user_id == user.id)
        .group_by(UserGameSource.platform)
        .all()
    )
    counts: dict[str, int] = {}
    for platform, n in rows:
        key = platforms.PLAYSTATION if platform in platforms.PS_CONSOLES else platform
        counts[key] = counts.get(key, 0) + n
    return counts


def _steam_game_count(db: Session, user: User) -> int:
    return (
        db.query(func.count(UserGame.id))
        .join(Game, Game.id == UserGame.game_id)
        .filter(UserGame.user_id == user.id, Game.steam_appid.isnot(None))
        .scalar()
    ) or 0


def _source_for(platform: str, account: Optional[PlatformAccount], game_count: int) -> SyncSourceRead:
    base = {"platform": platform, "label": platforms.label(platform)}
    if account is None:
        return SyncSourceRead(**base, linked=False, status="not_connected")

    fields = {
        **base,
        "linked": True,
        "game_count": game_count,
        "last_sync_at": _iso(account.last_sync_at),
    }
    if account.oauth_token is token_crypto.UNREADABLE:
        # Saved sign-in cannot be decrypted (key lost or changed): same
        # "reconnect" state an expired sign-in produces.
        return SyncSourceRead(
            **fields, status="needs_attention", error_code=TOKEN_EXPIRED,
            error_detail=sync_messages.TOKEN_UNREADABLE, action="reconnect",
        )
    if account.sync_started_at is not None or sync_state.is_queued(account, datetime.now(timezone.utc)):
        return SyncSourceRead(**fields, status="syncing")
    if account.sync_last_error:
        code = classify_error(account.sync_last_error, account.sync_outcome)
        return SyncSourceRead(
            **fields, status="needs_attention", error_code=code,
            error_detail=sync_state.sanitize_error(account.sync_last_error), action=_action_for(code),
        )
    if account.last_sync_at is None:
        # Steam's account exists from the first sign-in, so its first import is
        # already under way; any other platform was linked and never synced.
        if platform == platforms.STEAM:
            return SyncSourceRead(**fields, status="syncing")
        return SyncSourceRead(
            **fields, status="needs_attention", error_code=NOT_SYNCED_YET, action="retry",
        )
    return SyncSourceRead(**fields, status="synced")


def build_sources(db: Session, user: User) -> list[SyncSourceRead]:
    """One entry per platform, in the fixed order of ``platforms.ALL``."""
    accounts = {a.platform: a for a in db.query(PlatformAccount).filter(PlatformAccount.user_id == user.id)}
    counts = _source_counts(db, user)
    counts[platforms.STEAM] = _steam_game_count(db, user)
    return [_source_for(p, accounts.get(p), counts.get(p, 0)) for p in platforms.ALL]


def build_details(db: Session, user: User, now: datetime) -> SyncDetailsRead:
    """
    Details loading for this user's games only.

    A game counts as done once both its genres (IGDB) and play-time estimate
    (HowLongToBeat) have been attempted.
    """
    both = (Game.igdb_enriched_at.isnot(None)) & (Game.hltb_enriched_at.isnot(None))
    total, done, hltb_done, last_igdb, last_hltb = (
        db.query(
            func.count(UserGame.id),
            func.coalesce(func.sum(case((both, 1), else_=0)), 0),
            func.coalesce(func.sum(case((Game.hltb_enriched_at.isnot(None), 1), else_=0)), 0),
            func.max(Game.igdb_enriched_at),
            func.max(Game.hltb_enriched_at),
        )
        .join(Game, Game.id == UserGame.game_id)
        .filter(UserGame.user_id == user.id)
        .one()
    )
    stamps = [sync_state.ensure_aware_utc(t) for t in (last_igdb, last_hltb) if t is not None]
    last_progress = max(stamps) if stamps else None

    blocked_reason = None
    if total == 0:
        state = "idle"
    elif done >= total:
        state = "done"
    elif last_progress is not None and sync_state.ensure_aware_utc(now) - last_progress > DETAILS_BLOCKED_AFTER:
        state, blocked_reason = "blocked", "no_progress"
    else:
        state = "running"

    return SyncDetailsRead(
        total_games=total, details_done=int(done), hltb_done=int(hltb_done),
        state=state, blocked_reason=blocked_reason, last_progress_at=_iso(last_progress),
    )
