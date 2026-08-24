"""
Catalog API endpoints - browse master game database.
"""
import logging
import time
from fastapi import APIRouter, Depends, Query, BackgroundTasks
from sqlalchemy import and_
from sqlalchemy.orm import Session
from database import get_db
from api.deps import current_user
from models import Game, User, UserGame
from schemas import UserGameRead

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("")
def get_catalog(
    search: str = Query(default="", description="Search query for game name"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Browse the master game database.

    Games already in the library are *included* rather than filtered out, and
    carry `in_library` plus their real library values. Hiding them made a game
    you own indistinguishable from one the catalog has never heard of: searching
    for it returned nothing at all, which reads as "not in the database".
    """
    start_time = time.time()

    # Outer join rather than an exclusion, restricted to this user so another
    # account's library can never decide what you see.
    query = (
        db.query(Game, UserGame)
        .outerjoin(
            UserGame,
            and_(UserGame.game_id == Game.id, UserGame.user_id == user.id),
        )
    )

    if search.strip():
        query = query.filter(Game.name.ilike(f"%{search.lower()}%"))

    rows = (
        query
        .order_by(Game.release_year.desc().nullslast(), Game.igdb_rating.desc().nullslast())
        .limit(limit)
        .offset(offset)
        .all()
    )

    result = [_catalog_entry(game, entry, user) for game, entry in rows]

    elapsed = (time.time() - start_time) * 1000  # Convert to ms
    logger.info(
        f"Catalog query completed in {elapsed:.0f}ms: "
        f"search='{search}', limit={limit}, offset={offset}, results={len(result)}"
    )

    return result


def _catalog_entry(game: Game, entry: UserGame | None, user: User) -> dict:
    """
    One catalog row, shaped like a UserGame for the frontend.

    An owned game reports its real status, playtime and rating; an unowned one
    reports the neutral "catalog" defaults.
    """
    return {
        # 0 rather than None when unowned — the frontend keys on a number here.
        "id": entry.id if entry else 0,
        "user_id": user.id,
        "game_id": game.id,
        "in_library": entry is not None,
        "platforms": entry.platforms if entry else [],
        "steam_appid": game.steam_appid,
        "name": game.name,
        "header_image": game.header_image,
        "playtime_minutes": (entry.playtime_minutes or 0) if entry else 0,
        "status": entry.status if entry else "catalog",
        "status_locked": bool(entry.status_locked) if entry else False,
        "hidden": bool(entry.hidden) if entry else False,
        "is_favorite": bool(entry.is_favorite) if entry else False,
        "personal_rating": entry.personal_rating if entry else None,
        "notes": entry.notes if entry else None,
        "last_played_at": entry.last_played.isoformat() if entry and entry.last_played else None,
        "achievement_count": (entry.achievement_count or 0) if entry else 0,
        "achievement_unlocked": (entry.achievement_unlocked or 0) if entry else 0,
        "achievements_total": (entry.achievement_count or 0) if entry else 0,
        "achievements_unlocked": (entry.achievement_unlocked or 0) if entry else 0,
        "achievements_percentage": _achievement_pct(entry),
        "game": {
            "id": game.id,
            "steam_appid": game.steam_appid,
            "igdb_id": game.igdb_id,
            "name": game.name,
            "description": game.description,
            "header_image": game.header_image,
            "genres": game.genres or [],
            "themes": game.themes or [],
            "game_modes": game.game_modes or [],
            "player_perspectives": game.player_perspectives or [],
            "developer": game.developer,
            "publisher": game.publisher,
            "release_year": game.release_year,
            "igdb_rating": game.igdb_rating,
            "igdb_rating_count": game.igdb_rating_count,
            "igdb_aggregated_rating": game.igdb_aggregated_rating,
            "igdb_enriched_at": game.igdb_enriched_at.isoformat() if game.igdb_enriched_at else None,
            "hltb_main": game.hltb_main,
            "hltb_extra": game.hltb_extra,
            "hltb_completionist": game.hltb_completionist,
            "hltb_enriched_at": game.hltb_enriched_at.isoformat() if game.hltb_enriched_at else None,
        },
    }


def _achievement_pct(entry: UserGame | None) -> float:
    if not entry or not entry.achievement_count:
        return 0.0
    return round(100.0 * (entry.achievement_unlocked or 0) / entry.achievement_count, 1)


@router.post("/enrich/{game_id}")
async def enrich_catalog_game(
    game_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Trigger enrichment for a catalog game when user opens it.
    - Fetches Steam appid from IGDB if missing
    - Enriches HLTB times if missing
    Runs synchronously and returns immediately after enrichment.
    """
    game = db.query(Game).filter(Game.id == game_id).first()
    
    if not game:
        return {"status": "not_found", "game_id": game_id}
    
    enriched_steam = False
    enriched_hltb = False
    
    # 1. Fetch Steam appid from IGDB if missing
    if not game.steam_appid and game.igdb_id:
        logger.info(f"Fetching Steam appid for game_id={game_id} ({game.name}) from IGDB")
        try:
            from api.igdb import igdb_query
            query = f"fields external_games.uid,external_games.category; where id = {game.igdb_id};"
            results = await igdb_query("games", query)
            
            if results and len(results) > 0:
                igdb_game = results[0]
                from services.igdb_catalog import _extract_steam_appid
                steam_appid = _extract_steam_appid(igdb_game)
                
                if steam_appid:
                    game.steam_appid = steam_appid
                    db.commit()
                    enriched_steam = True
                    logger.info(f"✅ Added Steam appid {steam_appid} for game_id={game_id} ({game.name})")
                else:
                    logger.info(f"⚠️ No Steam appid found in IGDB for game_id={game_id} ({game.name})")
        except Exception as e:
            logger.error(f"❌ Failed to fetch Steam appid for game_id={game_id}: {e}")
    
    # 2. Enrich HLTB if missing
    if not game.hltb_enriched_at:
        from api.hltb import enrich_game_hltb
        
        logger.info(f"Starting HLTB enrichment for game_id={game_id} ({game.name})")
        try:
            success = await enrich_game_hltb(game, db)
            if success:
                enriched_hltb = True
                logger.info(f"✅ HLTB enrichment completed for game_id={game_id} ({game.name})")
            else:
                logger.warning(f"⚠️ HLTB enrichment returned no data for game_id={game_id} ({game.name})")
        except Exception as e:
            logger.error(f"❌ HLTB enrichment failed for game_id={game_id}: {e}")
    
    return {
        "status": "enriched" if (enriched_steam or enriched_hltb) else "already_enriched",
        "game_id": game_id,
        "enriched_steam": enriched_steam,
        "enriched_hltb": enriched_hltb,
        "steam_appid": game.steam_appid
    }
