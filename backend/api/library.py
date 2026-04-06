import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from sqlalchemy.orm import Session, joinedload
from typing import Optional

from database import get_db
from models import User, UserGame, Game
from schemas import UserGameRead, UserGameUpdate, VALID_STATUSES

router = APIRouter()
logger = logging.getLogger(__name__)


def _ensure_aware_utc(dt: datetime) -> datetime:
    """Coerce naive datetimes to UTC-aware for safe subtraction.

    - PostgreSQL ``TIMESTAMP WITHOUT TIME ZONE`` is naive.
    - Tests may mock ``datetime.now`` to return naive UTC.
    Mixing naive + aware raises *TypeError* → 500 on ``POST .../sync``.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_user_or_404(steam_id: str, db: Session) -> User:
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found. Please sync library first.")
    return user


def _base_library_query(user: User, db: Session, include_hidden: bool = False):
    q = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .filter(UserGame.user_id == user.id)
    )
    if not include_hidden:
        q = q.filter(UserGame.hidden.is_(False))
    return q


@router.get("/{steam_id}", response_model=list[UserGameRead])
def get_library(
    steam_id: str,
    include_hidden: bool = False,
    limit: int = Query(500, le=500),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    user = get_user_or_404(steam_id, db)
    query = _base_library_query(user, db, include_hidden)
    return query.offset(offset).limit(limit).all()


@router.get("/{steam_id}/hidden", response_model=list[UserGameRead])
def get_hidden_games(steam_id: str, db: Session = Depends(get_db)):
    user = get_user_or_404(steam_id, db)
    return (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .filter(UserGame.user_id == user.id, UserGame.hidden.is_(True))
        .order_by(UserGame.playtime_minutes.desc())
        .all()
    )


@router.get("/{steam_id}/game/{steam_appid}", response_model=UserGameRead)
def get_user_game(steam_id: str, steam_appid: int, db: Session = Depends(get_db)):
    user = get_user_or_404(steam_id, db)
    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .join(Game)
        .filter(UserGame.user_id == user.id, Game.steam_appid == steam_appid)
        .first()
    )
    if not ug:
        raise HTTPException(status_code=404, detail="Game not in library")
    return ug


@router.patch("/{steam_id}/game/{steam_appid}", response_model=UserGameRead)
def update_user_game(
    steam_id: str,
    steam_appid: int,
    update: UserGameUpdate,
    db: Session = Depends(get_db),
):
    user = get_user_or_404(steam_id, db)
    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .join(Game)
        .filter(UserGame.user_id == user.id, Game.steam_appid == steam_appid)
        .first()
    )
    if not ug:
        raise HTTPException(status_code=404, detail="Game not in library")

    if update.status is not None:
        if update.status not in VALID_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {VALID_STATUSES}")
        ug.status = update.status
        ug.status_locked = True  # user explicitly set — protect from auto-overwrite

    if update.personal_rating is not None:
        if not 1 <= update.personal_rating <= 10:
            raise HTTPException(status_code=422, detail="Rating must be 1-10")
        ug.personal_rating = update.personal_rating

    if update.notes is not None:
        ug.notes = update.notes

    if update.hidden is not None:
        ug.hidden = update.hidden

    if update.is_favorite is not None:
        ug.is_favorite = update.is_favorite

    db.commit()
    db.refresh(ug)
    return ug


@router.post("/{steam_id}/recalculate-statuses")
def recalculate_statuses(steam_id: str, db: Session = Depends(get_db)):
    """
    Re-apply the auto-status logic to all non-locked user_games using existing
    playtime/achievement data — no Steam API calls required.
    """
    user = get_user_or_404(steam_id, db)

    games = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.status_locked.is_(False))
        .all()
    )

    updated = 0
    for ug in games:
        if ug.playtime_minutes == 0:
            new_status = "backlog"
        elif ug.achievement_count > 0 and ug.achievement_score == 100.0:
            new_status = "played"
        else:
            new_status = "playing"

        if ug.status != new_status:
            ug.status = new_status
            updated += 1

    db.commit()

    from api.stats import _invalidate
    _invalidate(steam_id)

    return {"updated": updated, "total": len(games)}


@router.get("/{steam_id}/sync-status")
def get_sync_status(steam_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        return {"status": "not_started"}
    if not user.last_sync_at:
        return {"status": "syncing"}
    game_count = db.query(UserGame).filter(UserGame.user_id == user.id).count()
    return {
        "status": "complete",
        "last_sync_at": user.last_sync_at.isoformat(),
        "game_count": game_count,
    }


@router.post("/{steam_id}/sync", status_code=202)
async def trigger_sync(steam_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()

    if user and user.last_sync_at:
        now = _ensure_aware_utc(datetime.now(timezone.utc))
        last = _ensure_aware_utc(user.last_sync_at)
        if (now - last) < timedelta(minutes=5):
            return {"status": "recently_synced", "steam_id": steam_id}

    if not user:
        user = User(steam_id=steam_id)
        db.add(user)
        db.commit()

    background_tasks.add_task(_sync_library_bg, steam_id)
    return {"status": "syncing", "steam_id": steam_id}


async def _sync_library_bg(steam_id: str) -> None:
    from database import SessionLocal
    from api.steam import (
        fetch_owned_games, fetch_player_summary, fetch_achievements,
        upsert_user, upsert_game, upsert_user_game,
    )

    db = SessionLocal()
    try:
        profile = await fetch_player_summary(steam_id)
        if not profile:
            logger.warning("Sync skipped: Steam profile not found for %s", steam_id)
            return

        user = upsert_user(db, steam_id, profile)
        games_raw = await fetch_owned_games(steam_id)

        played = [g for g in games_raw if g.get("playtime_forever", 0) > 0]
        unplayed = [g for g in games_raw if g.get("playtime_forever", 0) == 0]

        ach_call_count = 0
        for sg in played:
            game = upsert_game(db, sg)
            if ach_call_count > 0 and ach_call_count % 10 == 0:
                await asyncio.sleep(0.15)
            ach = await fetch_achievements(steam_id, sg["appid"])
            ach_call_count += 1
            upsert_user_game(db, user, game, sg, ach)

        empty_ach = {"total": 0, "unlocked": 0, "score": 0.0}
        for sg in unplayed:
            game = upsert_game(db, sg)
            upsert_user_game(db, user, game, sg, empty_ach)

        user.last_sync_at = datetime.now(timezone.utc)
        db.commit()
        logger.info("Sync complete for %s — %d games", steam_id, len(games_raw))

        # Bust the stats cache so the next page load reflects fresh data
        from api.stats import _invalidate
        _invalidate(steam_id)

        # Enrich unenriched games with IGDB metadata and HLTB times in-process
        # (limited batches so it completes quickly without blocking the response)
        await _enrich_batch(db)
    except Exception:
        logger.exception("Sync failed for %s", steam_id)
    finally:
        db.close()


async def _enrich_batch(db) -> None:
    """Enrich up to 50 unenriched games with IGDB + HLTB data after a sync."""
    try:
        from models import Game
        from api.igdb import enrich_game
        from api.hltb import enrich_game_hltb

        igdb_pending = db.query(Game).filter(Game.igdb_enriched_at.is_(None)).limit(50).all()
        for game in igdb_pending:
            try:
                await enrich_game(game, db)
            except Exception:
                pass

        hltb_pending = db.query(Game).filter(Game.hltb_enriched_at.is_(None)).limit(30).all()
        for game in hltb_pending:
            try:
                await enrich_game_hltb(game, db)
            except Exception:
                pass

        if igdb_pending or hltb_pending:
            logger.info("Post-sync enrichment: %d IGDB, %d HLTB", len(igdb_pending), len(hltb_pending))
    except Exception:
        logger.exception("Post-sync enrichment failed (non-fatal)")
