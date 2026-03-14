"""
Admin API endpoints for maintenance tasks.
"""
import logging
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from models import Game, UserGame, Recommendation

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/cleanup-dlc")
def cleanup_dlc_games(db: Session = Depends(get_db)):
    """
    Remove DLC and expansion games from the database.
    Deletes games where category = 1 (DLC) or category = 2 (expansion).
    Also removes associated UserGame and Recommendation entries.
    """
    # Find DLC/expansion games (category 1 = DLC, 2 = expansion, etc.)
    dlc_games = db.query(Game).filter(Game.category.in_([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14])).all()
    
    if not dlc_games:
        return {"status": "success", "deleted": 0, "message": "No DLC games found"}
    
    dlc_game_ids = [g.id for g in dlc_games]
    dlc_count = len(dlc_game_ids)
    
    # Delete associated UserGame entries
    user_games_deleted = db.query(UserGame).filter(UserGame.game_id.in_(dlc_game_ids)).delete(synchronize_session=False)
    
    # Delete associated Recommendation entries
    recs_deleted = db.query(Recommendation).filter(Recommendation.game_id.in_(dlc_game_ids)).delete(synchronize_session=False)
    
    # Delete the games themselves
    games_deleted = db.query(Game).filter(Game.id.in_(dlc_game_ids)).delete(synchronize_session=False)
    
    db.commit()
    
    logger.info(
        "Cleaned up %d DLC/expansion games, %d user_games entries, %d recommendations",
        games_deleted, user_games_deleted, recs_deleted
    )
    
    return {
        "status": "success",
        "deleted": games_deleted,
        "user_games_deleted": user_games_deleted,
        "recommendations_deleted": recs_deleted,
        "message": f"Removed {games_deleted} DLC/expansion games from database"
    }
