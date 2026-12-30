"""
Master game database management endpoints.
Handles ingestion, progress tracking, and status reporting.
"""
import logging
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database import get_db
from models import Game
from config import get_settings
from services.redis_client import safe_redis_from_url
from services.igdb_catalog import (
    MASTER_DB_PROGRESS_KEY,
    MASTER_DB_CANCELLED_KEY,
    MASTER_DB_PROGRESS_TTL,
    MASTER_DB_CANCELLED_TTL,
)

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()


@router.get("/status")
def get_master_db_status(db: Session = Depends(get_db)):
    """
    Get master database status: total games, ingestion progress.
    
    Progress states:
    - idle: no ingestion running
    - in_progress: ingestion running (returns batch:total:count)
    - complete: ingestion finished
    - held_back: paused by IGDB call policy / rate limit
    - failed: last ingestion failed
    """
    redis_client = safe_redis_from_url(settings.redis_url)

    # Get total games in database
    total_games = db.query(Game).count()

    # Get progress from Redis
    progress_raw = redis_client.get(MASTER_DB_PROGRESS_KEY) if redis_client else None
    
    if not progress_raw:
        return {
            "total_games": total_games,
            "status": "idle",
            "progress": None,
        }
    
    progress_str = progress_raw.decode()
    
    if progress_str in ("idle", "complete", "failed", "held_back"):
        return {
            "total_games": total_games,
            "status": progress_str,
            "progress": None,
        }
    
    # Parse progress: "batch:total:count"
    try:
        parts = progress_str.split(":")
        if len(parts) == 3:
            current_batch = int(parts[0])
            total_batches = int(parts[1])
            games_count = int(parts[2])
            
            return {
                "total_games": total_games,
                "status": "in_progress",
                "progress": {
                    "current_batch": current_batch + 1,  # 1-indexed for UI
                    "total_batches": total_batches,
                    "games_ingested": games_count,
                    "percentage": round((current_batch / total_batches) * 100, 1),
                },
            }
    except (ValueError, IndexError):
        pass
    
    return {
        "total_games": total_games,
        "status": "unknown",
        "progress": None,
    }


@router.post("/start")
def start_master_db_ingestion():
    """
    Start or resume master database ingestion.
    Returns task ID for tracking.
    """
    from tasks.sync_tasks import ingest_master_database_task
    
    redis_client = safe_redis_from_url(settings.redis_url)
    progress_raw = redis_client.get(MASTER_DB_PROGRESS_KEY) if redis_client else None
    
    # Check if already running
    if progress_raw:
        progress_str = progress_raw.decode()
        if progress_str not in ["complete", "failed", "idle", "held_back"]:
            # Already in progress
            parts = progress_str.split(":")
            if len(parts) == 3:
                return {
                    "status": "already_running",
                    "message": "Ingestion is already in progress",
                }
    
    if redis_client:
        redis_client.delete(MASTER_DB_CANCELLED_KEY)

    # Start task
    task = ingest_master_database_task.delay()
    
    return {
        "status": "started",
        "task_id": task.id,
        "message": "Master database ingestion started",
    }


@router.post("/cancel")
def cancel_master_db_ingestion():
    """
    Cancel running master database ingestion.
    Progress is preserved for resume and auto-resume stays paused until resumed manually.
    """
    redis_client = safe_redis_from_url(settings.redis_url)
    if redis_client:
        redis_client.setex(MASTER_DB_PROGRESS_KEY, MASTER_DB_PROGRESS_TTL, "idle")
        redis_client.setex(MASTER_DB_CANCELLED_KEY, MASTER_DB_CANCELLED_TTL, "1")
    
    return {
        "status": "cancelled",
        "message": "Ingestion cancelled. Progress saved for resume.",
    }
