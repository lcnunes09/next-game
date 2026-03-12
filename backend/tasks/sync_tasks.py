"""
Celery tasks for background processing:
- Library sync from Steam
- IGDB enrichment
- HLTB enrichment
- Model retraining
- Recommendation refresh
"""
import asyncio
import time
from tasks.celery_app import celery_app
from config import get_settings

settings = get_settings()


def run_async(coro):
    """Run an async coroutine from a sync Celery task."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


@celery_app.task(name="tasks.sync_tasks.sync_library_task", bind=True, max_retries=3)
def sync_library_task(self, steam_id: str = None):
    """Sync Steam library for a user (or default from env)."""
    from database import SessionLocal
    from api.steam import (
        fetch_owned_games, fetch_player_summary, fetch_achievements,
        upsert_user, upsert_game, upsert_user_game,
    )
    from datetime import datetime, timezone

    target_steam_id = steam_id or settings.steam_user_id
    if not target_steam_id:
        return {"error": "No steam_id provided"}

    db = SessionLocal()
    try:
        profile = run_async(fetch_player_summary(target_steam_id))
        if not profile:
            return {"error": "Steam profile not found or private"}

        user = upsert_user(db, target_steam_id, profile)
        games_raw = run_async(fetch_owned_games(target_steam_id))

        played = [g for g in games_raw if g.get("playtime_forever", 0) > 0]
        unplayed = [g for g in games_raw if g.get("playtime_forever", 0) == 0]
        empty_ach = {"total": 0, "unlocked": 0, "score": 0.0}

        for i, sg in enumerate(played):
            game = upsert_game(db, sg)
            if i > 0 and i % 10 == 0:
                time.sleep(0.15)
            ach = run_async(fetch_achievements(target_steam_id, sg["appid"]))
            upsert_user_game(db, user, game, sg, ach)

        for sg in unplayed:
            game = upsert_game(db, sg)
            upsert_user_game(db, user, game, sg, empty_ach)

        user.last_sync_at = datetime.now(timezone.utc)
        db.commit()
        result = {"synced": len(games_raw), "steam_id": target_steam_id}
        return result
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.enrich_igdb_task", bind=True, max_retries=3)
def enrich_igdb_task(self):
    """Enrich unenriched games with IGDB metadata."""
    from database import SessionLocal
    from models import Game
    from api.igdb import enrich_game

    db = SessionLocal()
    try:
        games = (
            db.query(Game)
            .filter(Game.igdb_enriched_at.is_(None), Game.steam_appid.isnot(None))
            .limit(50)
            .all()
        )
        results = []
        for game in games:
            try:
                success = run_async(enrich_game(game, db))
                results.append({"appid": game.steam_appid, "success": success})
            except Exception:
                results.append({"appid": game.steam_appid, "success": False})
        return {"enriched": len(results)}
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.enrich_hltb_task", bind=True, max_retries=3)
def enrich_hltb_task(self):
    """Enrich unenriched games with HowLongToBeat times."""
    from database import SessionLocal
    from models import Game
    from api.hltb import enrich_game_hltb

    db = SessionLocal()
    try:
        games = db.query(Game).filter(Game.hltb_enriched_at.is_(None)).limit(30).all()
        results = []
        for game in games:
            try:
                success = run_async(enrich_game_hltb(game, db))
                results.append({"appid": game.steam_appid, "success": success})
            except Exception:
                results.append({"appid": game.steam_appid, "success": False})
        return {"enriched": len(results)}
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.retrain_models_task", bind=True, max_retries=2)
def retrain_models_task(self):
    """Retrain ALS and content-based models."""
    from database import SessionLocal
    from recommender.hybrid import retrain_models

    db = SessionLocal()
    try:
        retrain_models(db)
        return {"status": "retrained"}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.ingest_catalog_task", bind=True, max_retries=2)
def ingest_catalog_task(self, limit: int = None):
    """Ingest discover catalog from IGDB (top games by rating). Idempotent; triggers model retrain after."""
    from database import SessionLocal
    from services.igdb_catalog import ingest_catalog
    from recommender.hybrid import retrain_models

    db = SessionLocal()
    try:
        count = run_async(ingest_catalog(db, limit=limit))
        retrain_models(db)
        return {"status": "ok", "ingested": count}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.refresh_recommendations_task", bind=True, max_retries=3)
def refresh_recommendations_task(self, steam_id: str):
    """Generate and save fresh recommendations for a user."""
    from database import SessionLocal
    from models import User
    from recommender.hybrid import generate_recommendations, save_recommendations

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.steam_id == steam_id).first()
        if not user:
            return {"error": "User not found"}
        recs = generate_recommendations(user, db)
        save_recommendations(user, db, recs)
        return {"status": "ok", "count": len(recs)}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60)
    finally:
        db.close()
