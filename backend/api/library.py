import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from sqlalchemy.orm import Session, joinedload
from typing import Optional

from database import get_db
from models import User, UserGame, Game
from schemas import UserGameRead, UserGameUpdate, VALID_STATUSES
from api.steam import compute_auto_status, get_or_create_user_for_session

router = APIRouter()
logger = logging.getLogger(__name__)

# If a sync crashes after setting library_sync_started_at, recover by treating as idle after this age.
STALE_SYNC_MAX_AGE = timedelta(minutes=90)


def _ensure_aware_utc(dt: datetime) -> datetime:
    """Coerce naive datetimes to UTC-aware for safe subtraction.

    - PostgreSQL ``TIMESTAMP WITHOUT TIME ZONE`` is naive.
    - Tests may mock ``datetime.now`` to return naive UTC.
    Mixing naive + aware raises *TypeError* → 500 on ``POST .../sync``.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_sync_stale(user: User, now: datetime) -> bool:
    if user.library_sync_started_at is None:
        return False
    started = _ensure_aware_utc(user.library_sync_started_at)
    now_u = _ensure_aware_utc(now)
    return (now_u - started) > STALE_SYNC_MAX_AGE


def _clear_library_sync_flag(steam_id: str) -> None:
    """Clear started-at when this process owned the sync (success, failure, or early exit)."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        u = db.query(User).filter(User.steam_id == steam_id).first()
        if u:
            u.library_sync_started_at = None
            db.commit()
    except Exception:
        logger.exception("Failed to clear library_sync_started_at for %s", steam_id)
    finally:
        db.close()


def _set_library_sync_error(steam_id: str, detail: str) -> None:
    """Persist a user-visible message when background sync fails (HTTP path)."""
    from database import SessionLocal

    safe = (detail or "Unknown error")[:500]
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.steam_id == steam_id).first()
        if u:
            u.library_sync_last_error = safe
            db.commit()
    except Exception:
        logger.exception("Failed to persist library_sync_last_error for %s", steam_id)
    finally:
        db.close()


def get_user_or_404(steam_id: str, db: Session) -> User:
    """Resolve the Steam user for library routes.

    Creates a minimal User row if none exists yet (session authenticated before first sync).
    """
    return get_or_create_user_for_session(db, steam_id)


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
        new_status = compute_auto_status(
            ug.playtime_minutes or 0,
            ug.achievement_count or 0,
            ug.achievement_unlocked or 0,
            float(ug.achievement_score or 0.0),
            has_last_played_signal=ug.last_played is not None,
        )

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
    now = datetime.now(timezone.utc)
    if user.library_sync_started_at is not None and _is_sync_stale(user, now):
        user.library_sync_started_at = None
        db.commit()
    game_count = db.query(UserGame).filter(UserGame.user_id == user.id).count()
    if user.library_sync_started_at is not None:
        return {
            "status": "syncing",
            "game_count": game_count,
            "last_sync_at": user.last_sync_at.isoformat() if user.last_sync_at else None,
        }
    if user.library_sync_last_error:
        return {
            "status": "error",
            "error": user.library_sync_last_error,
            "game_count": game_count,
            "last_sync_at": user.last_sync_at.isoformat() if user.last_sync_at else None,
        }
    if not user.last_sync_at:
        return {"status": "syncing"}
    return {
        "status": "complete",
        "last_sync_at": user.last_sync_at.isoformat(),
        "game_count": game_count,
    }


@router.post("/{steam_id}/sync", status_code=202)
async def trigger_sync(
    steam_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    force: bool = Query(False, description="Bypass 5-minute cooldown (manual Sync)"),
):
    now = datetime.now(timezone.utc)
    user = db.query(User).filter(User.steam_id == steam_id).with_for_update().first()

    if user:
        if user.library_sync_started_at is not None:
            if _is_sync_stale(user, now):
                user.library_sync_started_at = None
                db.commit()
                user = db.query(User).filter(User.steam_id == steam_id).with_for_update().first()
            else:
                return {"status": "syncing", "steam_id": steam_id}

        if user.last_sync_at and not force:
            n = _ensure_aware_utc(datetime.now(timezone.utc))
            last = _ensure_aware_utc(user.last_sync_at)
            if (n - last) < timedelta(minutes=5):
                return {"status": "recently_synced", "steam_id": steam_id}

        user.library_sync_started_at = datetime.now(timezone.utc)
        user.library_sync_last_error = None
    else:
        user = User(
            steam_id=steam_id,
            library_sync_started_at=datetime.now(timezone.utc),
            library_sync_last_error=None,
        )
        db.add(user)

    db.commit()

    background_tasks.add_task(_sync_library_bg, steam_id)
    return {"status": "syncing", "steam_id": steam_id}


async def _sync_library_bg(steam_id: str) -> None:
    from sqlalchemy.orm import joinedload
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
            _set_library_sync_error(
                steam_id,
                "Steam profile not found or private. Confirm STEAM_USER_ID matches your account and profile visibility.",
            )
            return

        user = upsert_user(db, steam_id, profile)
        games_raw = await fetch_owned_games(steam_id)

        played = [g for g in games_raw if g.get("playtime_forever", 0) > 0]
        played_ids = {g["appid"] for g in played}

        # Owned games Steam reports as 0 playtime but we already have achievement rows:
        # still refresh achievements (avoids wiping zeros in the unplayed pass).
        for ug in (
            db.query(UserGame)
            .options(joinedload(UserGame.game))
            .filter(UserGame.user_id == user.id)
            .all()
        ):
            g = ug.game
            if g is None or g.steam_appid is None:
                continue
            aid = g.steam_appid
            if aid in played_ids:
                continue
            if (ug.achievement_unlocked or 0) > 0 or (ug.achievement_count or 0) > 0:
                sg = next((x for x in games_raw if x["appid"] == aid), None)
                if sg:
                    played.append(sg)
                    played_ids.add(aid)

        unplayed = [
            g
            for g in games_raw
            if g.get("playtime_forever", 0) == 0 and g["appid"] not in played_ids
        ]

        # Fetch achievements for every owned game. Steam often reports playtime_forever=0
        # for titles you still have achievements on (offline play, alt clients, sync lag).
        # Previously only "played" rows hit GetPlayerAchievements — unplayed never did.
        games_for_achievements = played + unplayed
        logger.info(
            "Library sync: fetching achievements for %d owned games (%d with playtime>0, %d with 0)",
            len(games_for_achievements),
            len(played),
            len(unplayed),
        )

        ach_call_count = 0
        ach_fetched = 0
        ach_skipped = 0
        for sg in games_for_achievements:
            game = upsert_game(db, sg)
            if ach_call_count > 0 and ach_call_count % 10 == 0:
                await asyncio.sleep(0.15)
            ach = await fetch_achievements(steam_id, sg["appid"])
            ach_call_count += 1
            if ach is not None:
                ach_fetched += 1
            else:
                ach_skipped += 1
            upsert_user_game(db, user, game, sg, ach)

        user.last_sync_at = datetime.now(timezone.utc)
        user.library_sync_last_error = None
        db.commit()
        logger.info(
            "Sync complete for %s — %d games; achievement API: %d ok, %d skipped (fetches: %d)",
            steam_id,
            len(games_raw),
            ach_fetched,
            ach_skipped,
            len(games_for_achievements),
        )

        # Bust the stats cache so the next page load reflects fresh data
        from api.stats import _invalidate
        _invalidate(steam_id)

        try:
            await _enrich_batch(db)
        except Exception:
            logger.exception("Post-sync enrichment failed (non-fatal)")
    except Exception:
        logger.exception("Sync failed for %s", steam_id)
        _set_library_sync_error(
            steam_id,
            "Library sync failed. Check STEAM_API_KEY, Docker can reach the internet, and backend logs.",
        )
    finally:
        try:
            db.close()
        except Exception:
            pass
        _clear_library_sync_flag(steam_id)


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
