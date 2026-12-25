"""
Slow background fetch of Steam and PlayStation unlock dates
(specs/playtime-snapshots.md, Phase 4).

Why: Steam and PlayStation store the date of each achievement or trophy only
for games that were opened or finished. Xbox stores them on every sync. The
year wrap-up calendar, streaks and comebacks need dates for the older games
too, so this walks the rest of the library, a few games at a time.

How it stays gentle:
- Nothing happens until the owner starts it (`next-game data unlock-dates start`).
- A scheduler tick runs every ten minutes and fetches at most BATCH_SIZE games,
  only in the quiet hours (QUIET_START to QUIET_END, UTC) unless started with
  --anytime, waiting PAUSE_BETWEEN_GAMES seconds between games.
- Steam calls use the background lane of the shared request budget, so a
  person opening a game is never queued behind it.
- PlayStation games are skipped for that tick while the shared PlayStation
  budget is busy, and skipped (with a note, no attempt counted) while the
  PlayStation sign-in is missing or expired.
- It stops early when MAX_CONSECUTIVE_FAILURES fetches in a row return nothing.
- A game is given up on only after MAX_ATTEMPTS real answers of "no achievements".
  A failed call (network, rate limit, expired sign-in) uses no attempt; the game
  just waits RETRY_COOLDOWN before the next try, however many nights that takes.

Resumable: a mark row per game copy records what was done, so pause, stop,
a restart of the app or a crash lose nothing. Notes and logs hold fixed words
and counts only: never a token, a game name or an exception text.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

import platforms
from models import (
    PlatformAccount, UnlockBackfillMark, UnlockBackfillState, User, UserGame,
    UserGameAchievement, UserGameSource,
)
from services import achievement_detail
from services.rate_limiter import Lane

logger = logging.getLogger(__name__)

BATCH_SIZE = 5
PAUSE_BETWEEN_GAMES = 3.0
MAX_ATTEMPTS = 3
#: A game that gave no usable answer (an empty one, or a failed call) is left
#: alone this long before the next try, so a few awkward games cannot hog
#: every tick.
RETRY_COOLDOWN = timedelta(hours=6)
MAX_CONSECUTIVE_FAILURES = 3
#: Quiet hours in UTC: after the evening, before the 06:00 Steam sync.
QUIET_START = 1
QUIET_END = 6
#: A PlayStation game costs a handful of requests. The shared self-imposed
#: ceiling is 100 per 15 minutes (services/psn_rate_limit.py); the backfill
#: only goes ahead while the window is under this lower figure, so a sync or
#: an opened game always has room.
PSN_BACKFILL_CEILING = 40

_PSN_PLATFORMS = (platforms.PS5, platforms.PS4, platforms.PS3, platforms.PS_VITA)
_PLATFORMS = (platforms.STEAM, *_PSN_PLATFORMS)

NOTE_STOPPED_EARLY = "Stopped early: several fetches in a row returned nothing. Those games are tried again later."
NOTE_PSN_SIGN_IN = "PlayStation games skipped: the PlayStation sign-in is missing or has expired. Sign in again to continue them."
NOTE_NO_STEAM = "Steam games skipped: no Steam account is linked."


def in_quiet_hours(moment: datetime) -> bool:
    return QUIET_START <= moment.astimezone(timezone.utc).hour < QUIET_END


def psn_has_headroom() -> bool:
    """True when the shared PlayStation request window is under the backfill ceiling."""
    from config import get_settings
    from services import psn_rate_limit

    try:
        return psn_rate_limit.requests_in_window(get_settings().redis_url) < PSN_BACKFILL_CEILING
    except Exception:  # Redis down: PlayStation fails closed, so wait.
        return False


# ── state ────────────────────────────────────────────────────────────────────

def get_state(db: Session, user: User) -> Optional[UnlockBackfillState]:
    return db.get(UnlockBackfillState, user.id)


def _set_status(db: Session, user: User, status: str, *, anytime: Optional[bool] = None,
                note: Optional[str] = "", started: bool = False) -> UnlockBackfillState:
    state = get_state(db, user)
    if state is None:
        state = UnlockBackfillState(user_id=user.id, status=status)
        db.add(state)
    state.status = status
    if anytime is not None:
        state.anytime = anytime
    if note != "":
        state.last_note = note
    if started:
        state.started_at = datetime.now(timezone.utc)
    db.commit()
    return state


def start(db: Session, user: User, *, anytime: bool = False) -> UnlockBackfillState:
    """Begin (or begin again after a stop). Games already done stay done."""
    return _set_status(db, user, "running", anytime=anytime, note=None, started=True)


def pause(db: Session, user: User) -> Optional[UnlockBackfillState]:
    state = get_state(db, user)
    if state is None or state.status != "running":
        return state
    return _set_status(db, user, "paused")


def resume(db: Session, user: User) -> Optional[UnlockBackfillState]:
    state = get_state(db, user)
    if state is None or state.status != "paused":
        return state
    return _set_status(db, user, "running")


def stop(db: Session, user: User) -> Optional[UnlockBackfillState]:
    state = get_state(db, user)
    if state is None or state.status in ("idle", "stopped", "done"):
        return state
    return _set_status(db, user, "stopped")


# ── what is left ─────────────────────────────────────────────────────────────

def _eligible(db: Session, user: User):
    """Game copies that could gain dates: a platform that stores them only on
    demand, at least one unlock counted, and no per-achievement detail yet."""
    has_detail = (
        db.query(UserGameAchievement.id)
        .filter(UserGameAchievement.user_game_source_id == UserGameSource.id)
        .exists()
    )
    return (
        db.query(UserGameSource)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGame.user_id == user.id)
        .filter(UserGameSource.platform.in_(_PLATFORMS))
        .filter(UserGameSource.achievements_unlocked > 0)
        .filter(~has_detail)
    )


def _marks(db: Session, user: User, outcome: str, *, at_limit: Optional[bool] = None) -> int:
    query = (
        db.query(func.count(UnlockBackfillMark.user_game_source_id))
        .join(UserGameSource, UserGameSource.id == UnlockBackfillMark.user_game_source_id)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGame.user_id == user.id, UnlockBackfillMark.outcome == outcome)
    )
    if at_limit is True:
        query = query.filter(UnlockBackfillMark.attempts >= MAX_ATTEMPTS)
    return query.scalar() or 0


def _naive_utc(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def candidates(db: Session, user: User, *, now: Optional[datetime] = None,
               ignore_cooldown: bool = False) -> list[UserGameSource]:
    """Games still to fetch, most recently played first. Unless ignore_cooldown,
    games tried within RETRY_COOLDOWN are left out."""
    exhausted = (
        db.query(UnlockBackfillMark.user_game_source_id)
        .filter(
            (UnlockBackfillMark.outcome == "done") | (UnlockBackfillMark.attempts >= MAX_ATTEMPTS)
        )
    )
    query = _eligible(db, user).filter(~UserGameSource.id.in_(exhausted))
    if not ignore_cooldown:
        cutoff = _naive_utc((now or datetime.now(timezone.utc)) - RETRY_COOLDOWN)
        cooling = db.query(UnlockBackfillMark.user_game_source_id).filter(UnlockBackfillMark.checked_at > cutoff)
        query = query.filter(~UserGameSource.id.in_(cooling))
    return (
        query
        .order_by(UserGameSource.last_played.is_(None), UserGameSource.last_played.desc(), UserGameSource.id)
        .all()
    )


def counts(db: Session, user: User) -> dict:
    """Totals only. done: dated games. gave_up: tried the maximum, nothing came back."""
    return {
        "done": _marks(db, user, "done"),
        "remaining": len(candidates(db, user, ignore_cooldown=True)),
        "gave_up": _marks(db, user, "failed", at_limit=True),
    }


# ── the fetch ────────────────────────────────────────────────────────────────

def _mark(db: Session, source: UserGameSource, outcome: str, now: datetime) -> None:
    """outcome: "done", "failed" (a real empty answer, uses an attempt) or
    "retry" (the call did not work, uses none)."""
    mark = db.get(UnlockBackfillMark, source.id)
    if mark is None:
        mark = UnlockBackfillMark(user_game_source_id=source.id, outcome=outcome, attempts=0)
        db.add(mark)
    if outcome != "retry":
        mark.attempts = (mark.attempts or 0) + 1
    mark.outcome = outcome
    mark.checked_at = _naive_utc(now)
    db.commit()


def _psn_signed_in(db: Session, user: User, now: datetime) -> bool:
    account = (
        db.query(PlatformAccount)
        .filter(PlatformAccount.user_id == user.id, PlatformAccount.platform == platforms.PLAYSTATION)
        .first()
    )
    if account is None or not account.oauth_token:
        return False
    expires = account.oauth_expires_at
    if expires is not None:
        expires = expires if expires.tzinfo else expires.replace(tzinfo=timezone.utc)
        if expires <= now:
            return False
    return True


def _steam_id(db: Session, user: User) -> Optional[str]:
    account = (
        db.query(PlatformAccount)
        .filter(PlatformAccount.user_id == user.id, PlatformAccount.platform == platforms.STEAM)
        .first()
    )
    return account.platform_user_id if account else None


async def run_batch(db: Session, user: User, *, now: Optional[datetime] = None) -> dict:
    """One scheduler tick: fetch up to BATCH_SIZE games, then return what happened."""
    now = now or datetime.now(timezone.utc)
    state = get_state(db, user)
    if state is None or state.status in ("idle", "stopped", "done"):
        return {"ran": False, "reason": "not started"}
    if state.status == "paused":
        return {"ran": False, "reason": "paused"}
    if not (state.anytime or in_quiet_hours(now)):
        return {"ran": False, "reason": "outside quiet hours"}

    if not candidates(db, user, ignore_cooldown=True):
        _set_status(db, user, "done", note="Finished: every game with unlocks has its dates.")
        return {"ran": False, "reason": "finished"}
    todo = candidates(db, user, now=now)
    if not todo:
        return {"ran": False, "reason": "waiting to retry"}

    steam_id = _steam_id(db, user)
    psn_ok = _psn_signed_in(db, user, now)
    notes: list[str] = []
    fetched = failures_in_row = 0
    handled = 0

    for source in todo:
        if handled >= BATCH_SIZE:
            break
        db.refresh(state)
        if state.status != "running":  # paused or stopped while this batch was working
            break
        is_psn = source.platform in _PSN_PLATFORMS
        if is_psn:
            if not psn_ok:
                if NOTE_PSN_SIGN_IN not in notes:
                    notes.append(NOTE_PSN_SIGN_IN)
                continue
            if not psn_has_headroom():
                continue
        elif not steam_id:
            if NOTE_NO_STEAM not in notes:
                notes.append(NOTE_NO_STEAM)
            continue

        if handled:
            await asyncio.sleep(PAUSE_BETWEEN_GAMES)
        handled += 1
        answer, rows = await achievement_detail.fetch_detail_outcome(
            db, source, steam_id=steam_id, lane=Lane.BACKGROUND,
        )
        _mark(db, source, "done" if rows else ("failed" if answer == "answered" else "retry"), now)
        if rows:
            fetched += 1
            failures_in_row = 0
        else:
            failures_in_row += 1
            if failures_in_row >= MAX_CONSECUTIVE_FAILURES:
                notes.append(NOTE_STOPPED_EARLY)
                break

    db.refresh(state)
    state.last_run_at = datetime.now(timezone.utc)
    if notes:
        state.last_note = notes[0]
    elif state.last_note in (NOTE_STOPPED_EARLY, NOTE_PSN_SIGN_IN, NOTE_NO_STEAM):
        state.last_note = None
    db.commit()
    logger.info("Unlock-date backfill tick: fetched=%d tried=%d", fetched, handled)
    return {"ran": True, "fetched": fetched, "tried": handled}
