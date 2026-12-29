"""
Sync state for one linked platform account.

This used to live on the users table as library_sync_started_at /
library_sync_last_error / last_sync_at, which could only ever describe a single
sync. With more than one platform that is wrong: a failing Xbox sync would make
the Steam library look broken, and "last synced" would mean nothing in
particular. State belongs to the account, so it lives on platform_accounts.
"""
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

import platforms
from models import PlatformAccount, User

logger = logging.getLogger(__name__)

#: A sync that dies after claiming the lock would block every later run, so
#: treat a claim older than this as abandoned.
STALE_SYNC_MAX_AGE = timedelta(minutes=90)

#: Steam's sync refreshes its claim every few games (see ``heartbeat``), so a
#: claim this old means the process holding it died, for example when a
#: container was rebuilt mid-sync. Waiting the full 90 minutes would leave the
#: Library page showing a frozen "Syncing" for no reason.
STEAM_STALE_AFTER = timedelta(minutes=15)

#: A press of Sync marks the account as queued. A worker normally starts within
#: seconds; if none has after this long, the press is treated as lost (worker
#: down or restarting) so the UI stops showing a sync nobody is running.
QUEUE_GRACE = timedelta(minutes=3)


def ensure_aware_utc(dt: datetime) -> datetime:
    """
    Normalise to timezone-aware UTC.

    PostgreSQL TIMESTAMP WITHOUT TIME ZONE reads back naive, and tests may patch
    datetime.now to return naive UTC. Mixing naive and aware raises TypeError.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_account(db: Session, user_id: int, platform: str) -> Optional[PlatformAccount]:
    return (
        db.query(PlatformAccount)
        .filter(PlatformAccount.user_id == user_id, PlatformAccount.platform == platform)
        .first()
    )


def get_by_identity(db: Session, platform: str, platform_user_id: str) -> Optional[PlatformAccount]:
    return (
        db.query(PlatformAccount)
        .filter(
            PlatformAccount.platform == platform,
            PlatformAccount.platform_user_id == platform_user_id,
        )
        .first()
    )


def ensure_account(
    db: Session,
    user: User,
    platform: str,
    platform_user_id: str,
    *,
    display_name: Optional[str] = None,
    avatar_url: Optional[str] = None,
    profile_url: Optional[str] = None,
) -> PlatformAccount:
    """Create or update the link between a user and one platform account."""
    account = get_account(db, user.id, platform)
    if account is None:
        account = PlatformAccount(
            user_id=user.id, platform=platform, platform_user_id=platform_user_id
        )
        db.add(account)

    account.platform_user_id = platform_user_id
    if display_name is not None:
        account.display_name = display_name
    if avatar_url is not None:
        account.avatar_url = avatar_url
    if profile_url is not None:
        account.profile_url = profile_url

    db.flush()
    return account


def skip_if_token_unreadable(db: Session, account: PlatformAccount) -> Optional[dict]:
    """
    A sync's guard for an account whose saved sign-in exists but cannot be read
    (the token encryption key changed). Records the reason where the Library
    page shows it and returns the skip result, or None when the token is usable.
    """
    from services import sync_messages, token_crypto

    if account.oauth_token is not token_crypto.UNREADABLE:
        return None
    record_result(account, SIGN_IN_FAILED, sync_messages.TOKEN_UNREADABLE)
    # A press of Sync may have queued this run; it will not start now.
    account.sync_queued_at = None
    db.commit()
    return {"skipped": "token_unreadable"}


def is_stale(account: PlatformAccount, now: datetime) -> bool:
    if account is None or account.sync_started_at is None:
        return False
    started = ensure_aware_utc(account.sync_started_at)
    limit = STEAM_STALE_AFTER if account.platform == platforms.STEAM else STALE_SYNC_MAX_AGE
    return (ensure_aware_utc(now) - started) > limit


def is_queued(account: PlatformAccount, now: datetime) -> bool:
    """True while a pressed Sync waits for a worker, within QUEUE_GRACE."""
    if account is None or account.sync_queued_at is None:
        return False
    return (ensure_aware_utc(now) - ensure_aware_utc(account.sync_queued_at)) <= QUEUE_GRACE


def try_queue(db: Session, account: PlatformAccount, now: datetime) -> bool:
    """
    Mark the account queued, atomically: of two simultaneous presses only one
    wins (an UPDATE guarded by the old value), so only one task is queued.
    """
    cutoff = now - QUEUE_GRACE
    claimed = (
        db.query(PlatformAccount)
        .filter(
            PlatformAccount.id == account.id,
            or_(PlatformAccount.sync_queued_at.is_(None), PlatformAccount.sync_queued_at < cutoff.replace(tzinfo=None)),
        )
        .update({PlatformAccount.sync_queued_at: now.replace(tzinfo=None)}, synchronize_session=False)
    )
    db.commit()
    db.refresh(account)
    return bool(claimed)


def heartbeat(account: PlatformAccount, now: datetime) -> None:
    """
    Tell everyone the running sync is still alive.

    Moves the claim's timestamp forward; the caller commits. A claim that stops
    being refreshed is eventually treated as abandoned by ``is_stale``.
    """
    account.sync_started_at = now


def clear_started(platform: str, platform_user_id: str) -> None:
    """
    Release the sync claim, on its own session.

    Called from background paths that may have failed partway, so it must not
    depend on the caller's session still being usable.
    """
    from database import SessionLocal

    db = SessionLocal()
    try:
        account = get_by_identity(db, platform, platform_user_id)
        if account:
            account.sync_started_at = None
            db.commit()
    except Exception:
        logger.exception("Failed to clear sync_started_at for %s:%s", platform, platform_user_id)
    finally:
        db.close()


_URL = re.compile(r"https?://[^\s'\"<>]+")
_CREDENTIAL_PAIR = re.compile(
    r"(?i)\b(access_token|refresh_token|id_token|token|npsso|api_key|apikey|key|secret|password|code|session_token)\b\s*[=:]\s*[^\s&'\",;]+"
)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){1,2}")


def _scrub_url(match: re.Match) -> str:
    parsed = urlsplit(match.group(0))
    return f"{parsed.scheme}://{parsed.hostname or ''}{parsed.path}"


def sanitize_error(detail: Optional[str]) -> str:
    """
    Text safe to store and return: no URL query strings or credentials, at most 500 characters.

    Exception text from an HTTP client can carry the request URL, and with it an
    API key or access token.
    """
    text = detail or "Unknown error"
    text = _URL.sub(_scrub_url, text)
    text = _BEARER.sub("[redacted]", text)
    text = _JWT.sub("[redacted]", text)
    text = _CREDENTIAL_PAIR.sub("[redacted]", text)
    return text[:500]


#: How a sync can end. Only SIGN_IN_FAILED asks for a new sign-in and switches the daily sync off for
#: the account; a stop for a cap, a slow-down or a pause never does.
OK = "ok"
PARTIAL = "partial"
THROTTLED = "throttled"
PAUSED = "paused"
SIGN_IN_FAILED = "sign_in_failed"
ERROR = "error"
OUTCOMES = (OK, PARTIAL, THROTTLED, PAUSED, SIGN_IN_FAILED, ERROR)


def record_result(account: PlatformAccount, outcome: str, message: Optional[str] = None) -> None:
    """Store how the last sync ended, with the message shown for it (sanitised; none for ok)."""
    if outcome not in OUTCOMES:
        raise ValueError(f"unknown sync outcome: {outcome}")
    account.sync_outcome = outcome
    account.sync_last_error = sanitize_error(message) if message else None


def outcome_for_stop(reason: Optional[str]) -> str:
    """The outcome of a sync that a call-policy stop ended: a reached cap is partial, a rest or an open
    breaker is paused, a slow-down is throttled, and a call that kept failing is an error. None of
    these is a rejected sign-in."""
    from services import call_policy

    if reason in (call_policy.SYNC_CAP, call_policy.DAILY_CAP):
        return PARTIAL
    if reason in (call_policy.PAUSED, call_policy.BREAKER_OPEN):
        return PAUSED
    if reason == call_policy.THROTTLED:
        return THROTTLED
    return ERROR


def record_stop(account: PlatformAccount, reason: Optional[str], message: Optional[str]) -> None:
    """Record a sync that ran to its end (no reason: ok) or that a call-policy stop cut short."""
    if reason is None:
        record_result(account, OK)
    else:
        record_result(account, outcome_for_stop(reason), message)


def clear_result(account: PlatformAccount) -> None:
    """Forget the last result, for a new link or a sync that is starting."""
    account.sync_outcome = None
    account.sync_last_error = None


def set_error(platform: str, platform_user_id: str, detail: str, outcome: str = ERROR) -> None:
    """Persist a user-visible failure message and its outcome, on its own session."""
    from database import SessionLocal

    safe = sanitize_error(detail)
    db = SessionLocal()
    try:
        account = get_by_identity(db, platform, platform_user_id)
        if account:
            record_result(account, outcome, safe)
            db.commit()
    except Exception:
        logger.exception("Failed to persist sync_last_error for %s:%s", platform, platform_user_id)
    finally:
        db.close()


# ── Steam convenience wrappers ────────────────────────────────────────────────
# Steam is currently the only platform the sync paths handle, and they identify
# a user by steamID64. These keep those call sites readable.

def steam_account(db: Session, steam_id: str) -> Optional[PlatformAccount]:
    return get_by_identity(db, platforms.STEAM, steam_id)


def steam_id_for(db: Session, user: User) -> Optional[str]:
    """The user's Steam id, or None if they have not linked Steam."""
    account = get_account(db, user.id, platforms.STEAM)
    return account.platform_user_id if account else None


def find_user_for_identity(db: Session, platform: str, platform_user_id: str) -> Optional[User]:
    """
    The user behind a platform identity, or None. Read-only, and one query:
    the user row comes with the account instead of through a second lookup.
    """
    account = (
        db.query(PlatformAccount)
        .options(joinedload(PlatformAccount.user))
        .filter(
            PlatformAccount.platform == platform,
            PlatformAccount.platform_user_id == platform_user_id,
        )
        .first()
    )
    return account.user if account is not None else None


def user_for_identity(db: Session, platform: str, platform_user_id: str) -> User:
    """
    Find or create the user behind a platform identity.

    The single place that turns "signed in as X on platform P" into a User row,
    so no caller has to know that Steam ids once lived on the users table.
    """
    account = get_by_identity(db, platform, platform_user_id)
    if account is not None:
        return account.user

    user = User()
    db.add(user)
    db.flush()
    ensure_account(db, user, platform, platform_user_id)
    return user


def clear_steam_started(steam_id: str) -> None:
    clear_started(platforms.STEAM, steam_id)


def set_steam_error(steam_id: str, detail: str, outcome: str = ERROR) -> None:
    set_error(platforms.STEAM, steam_id, detail, outcome)
