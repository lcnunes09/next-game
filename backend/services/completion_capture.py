"""
Capturing a real, evidence-backed date for when a game first reached 100%
achievement/trophy completion — never a fabricated "today" date, and never
overwritten once set, so it always reflects the true first completion.

Xbox needs no fetch: its normal sync already persists full per-achievement
detail (services/xbox_sync.py). Steam and PSN persist detail only lazily,
on demand (services/achievement_detail.py) — a source reaching 100% is
exactly the on-demand case that detail exists for, so this module triggers
that same fetch once, right when it happens, rather than for the whole
library up front.

library_rollup.recompute() stays pure/DB-only on purpose — this is a
separate step each platform's sync path calls right after it, since
fetching achievement detail is I/O, not a rollup computation.
"""
import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session, joinedload

import platforms
from models import PlatformAccount, UserGame, UserGameSource
from services import achievement_detail

logger = logging.getLogger(__name__)


def _is_source_complete(source: UserGameSource) -> bool:
    total = source.achievements_total or 0
    unlocked = source.achievements_unlocked or 0
    return total > 0 and unlocked >= total


def _date_from_achievements(source: UserGameSource) -> Optional[datetime]:
    """
    Prefer PSN's own Platinum trophy's earned date — the most meaningful
    single "completion date" this data can offer — over the latest of
    everything unlocked. Falls back to latest-unlocked when no platinum
    row exists (a title with no platinum tier) or on any other platform,
    where no such distinction exists at all.
    """
    rows = [a for a in source.achievements if a.unlocked and a.unlocked_at is not None]
    if not rows:
        return None
    platinum = next((a for a in rows if a.trophy_type == "platinum"), None)
    if platinum is not None:
        return platinum.unlocked_at
    return max(a.unlocked_at for a in rows)


def _apply(user_game: UserGame, source: UserGameSource, db: Session) -> Optional[datetime]:
    date = _date_from_achievements(source)
    if date is not None:
        user_game.completed_at = date
        db.flush()
    return date


def capture_completion_date_sync(db: Session, user_game: UserGame, source: UserGameSource) -> Optional[datetime]:
    """
    Xbox and PSN only — both resolvable without Steam's async httpx fetch
    (Xbox needs no fetch at all; PSN's underlying client is synchronous, so
    there is no real suspension point to bridge). No-ops when this source
    hasn't reached 100%, or the game already has a captured date (never
    overwritten, so a later re-sync of a different source can't clobber the
    true first-completion date).
    """
    if user_game.completed_at is not None or not _is_source_complete(source):
        return None

    if source.platform == platforms.XBOX:
        pass  # already persisted a few lines earlier in this same sync call
    elif source.platform in platforms.PS_CONSOLES:
        entries = achievement_detail.fetch_psn_entries(db, source)
        if entries:
            achievement_detail.upsert_achievements(db, source, entries)
    else:
        return None

    return _apply(user_game, source, db)


async def capture_completion_date_async(
    db: Session, user_game: UserGame, source: UserGameSource, *, steam_id: Optional[str],
) -> Optional[datetime]:
    """Steam only — the one platform whose detail fetch is genuinely async."""
    if user_game.completed_at is not None or not _is_source_complete(source):
        return None
    if source.platform != platforms.STEAM:
        return None

    await achievement_detail.fetch_and_persist_achievement_detail(db, source, steam_id=steam_id)
    return _apply(user_game, source, db)


def _steam_id_for(db: Session, user_id: int) -> Optional[str]:
    account = (
        db.query(PlatformAccount)
        .filter(PlatformAccount.user_id == user_id, PlatformAccount.platform == platforms.STEAM)
        .first()
    )
    return account.platform_user_id if account else None


async def backfill_completion_dates(db: Session, user_game_ids: Optional[list[int]] = None) -> int:
    """
    One-time catch-up for games already at 100% before completion capture
    existed — same shape as igdb_catalog.py's backfill_* family (a plain
    function, not a Celery task, invoked manually once via
    docker compose exec). Every future 100% completion is captured
    automatically by the sync paths themselves; this only clears the
    pre-existing backlog.

    Pass `user_game_ids` to backfill exactly those rows; omit to sweep the
    whole already-100% population. Commits per game so a run interrupted
    partway (e.g. PSN's own rate ceiling) keeps whatever it already
    resolved instead of losing it.
    """
    query = (
        db.query(UserGame)
        .options(joinedload(UserGame.sources))
        .filter(UserGame.achievement_score == 100.0, UserGame.completed_at.is_(None))
    )
    if user_game_ids is not None:
        query = query.filter(UserGame.id.in_(user_game_ids))
    user_games = query.all()

    resolved = 0
    for user_game in user_games:
        steam_id: Optional[str] = None
        for source in user_game.sources:
            if user_game.completed_at is not None:
                break  # an earlier source this same pass already resolved it
            if not _is_source_complete(source):
                continue
            if source.platform == platforms.STEAM:
                if steam_id is None:
                    steam_id = _steam_id_for(db, user_game.user_id)
                date = await capture_completion_date_async(db, user_game, source, steam_id=steam_id)
            else:
                date = capture_completion_date_sync(db, user_game, source)
            if date is not None:
                resolved += 1
        db.commit()

    logger.info(
        "Completion-date backfill: resolved %d of %d already-100%% games", resolved, len(user_games),
    )
    return resolved
