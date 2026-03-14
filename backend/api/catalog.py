"""
Catalog API endpoints - browse master game database.
"""
import logging
import time
from fastapi import APIRouter, Depends, Query, BackgroundTasks
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from database import get_db
from models import Game, User, UserGame
from schemas import UserGameRead
from api.library import get_user_or_404

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/{steam_id}")
def get_catalog(
    steam_id: str,
    search: str = Query(default="", description="Search query for game name"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db)
):
    """
    Get catalog games (games not in user's library) with pagination and search.
    Returns games with UserGame-like structure but with default values.
    Note: No response_model to allow flexible structure for catalog games.
    """
    start_time = time.time()
    user = get_user_or_404(steam_id, db)
    
    # Get all games not in user's library (using select() to avoid SQLAlchemy warning)
    library_game_ids_subquery = (
        select(Game.id)
        .join(UserGame)
        .where(UserGame.user_id == user.id)
        .scalar_subquery()
    )
    
    # Base query
    query = (
        db.query(Game)
        .filter(~Game.id.in_(library_game_ids_subquery))
        .options(joinedload(Game.user_games))
    )
    
    # Apply search filter if provided
    if search.strip():
        search_term = f"%{search.lower()}%"
        query = query.filter(Game.name.ilike(search_term))
    
    # Order and paginate
    catalog_games = (
        query
        .order_by(Game.release_year.desc().nullslast(), Game.igdb_rating.desc().nullslast())
        .limit(limit)
        .offset(offset)
        .all()
    )
    
    # Convert to UserGame-like structure for frontend compatibility
    result = []
    for game in catalog_games:
        result.append({
            "id": 0,  # No UserGame record (0 instead of None for frontend compatibility)
            "user_id": user.id,
            "game_id": game.id,
            "steam_appid": game.steam_appid,
            "name": game.name,
            "header_image": game.header_image,
            "playtime_minutes": 0,
            "status": "catalog",
            "status_locked": False,
            "hidden": False,
            "is_favorite": False,
            "personal_rating": None,
            "notes": None,
            "last_played_at": None,
            "achievements_total": 0,
            "achievements_unlocked": 0,
            "achievements_percentage": 0.0,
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
            }
        })
    
    elapsed = (time.time() - start_time) * 1000  # Convert to ms
    logger.info(
        f"Catalog query completed in {elapsed:.0f}ms: "
        f"search='{search}', limit={limit}, offset={offset}, results={len(result)}"
    )
    
    return result


@router.post("/{steam_id}/enrich/{game_id}")
async def enrich_catalog_game(
    steam_id: str,
    game_id: int,
    db: Session = Depends(get_db)
):
    """
    Trigger HLTB enrichment for a catalog game when user opens it.
    Runs synchronously and returns immediately after enrichment.
    """
    user = get_user_or_404(steam_id, db)
    game = db.query(Game).filter(Game.id == game_id).first()
    
    if not game:
        return {"status": "not_found", "game_id": game_id}
    
    # Skip if already enriched
    if game.hltb_enriched_at:
        return {"status": "already_enriched", "game_id": game_id}
    
    # Enrich immediately (it's fast enough - typically 1-3 seconds)
    from api.hltb import enrich_game_hltb
    
    logger.info(f"Starting HLTB enrichment for game_id={game_id} ({game.name})")
    try:
        success = await enrich_game_hltb(game, db)
        if success:
            logger.info(f"✅ HLTB enrichment completed for game_id={game_id} ({game.name})")
            return {"status": "enriched", "game_id": game_id}
        else:
            logger.warning(f"⚠️ HLTB enrichment returned no data for game_id={game_id} ({game.name})")
            return {"status": "no_data", "game_id": game_id}
    except Exception as e:
        logger.error(f"❌ HLTB enrichment failed for game_id={game_id}: {e}")
        return {"status": "error", "game_id": game_id, "error": str(e)}
