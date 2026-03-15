import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func

from database import get_db
from models import User, Recommendation, UserWishlist, Game, RecommendationDelivered, RecommendationViewed, RecommendationInteracted, UserGame, UserProfile
from schemas import (
    RecommendationRead,
    DiscoverItemRead,
    WishlistItemRead,
    GameRead,
    RecommendationViewedCreate,
    RecommendationInteractedCreate,
)
from recommender.rec_strength import calculate_strength_score, format_strength_factors

router = APIRouter()
logger = logging.getLogger(__name__)

# Simple in-memory flag to avoid queuing the same job twice concurrently
_refreshing: set[str] = set()


@router.get("/{steam_id}", response_model=list[RecommendationRead])
def get_recommendations(steam_id: str, limit: int = 20, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    recs = (
        db.query(Recommendation)
        .options(joinedload(Recommendation.game))
        .filter(Recommendation.user_id == user.id)
        .order_by(Recommendation.score.desc())
        .limit(limit)
        .all()
    )

    # Phase 0A: Log RecommendationDelivered events
    batch_id = str(uuid.uuid4())
    for idx, rec in enumerate(recs, start=1):
        delivered_event = RecommendationDelivered(
            user_id=user.id,
            game_id=rec.game_id,
            rank_position=idx,
            recommendation_batch_id=batch_id,
            model_version="tfidf_v1",
            ranking_config_version="baseline_v1",
        )
        db.add(delivered_event)
    
    try:
        db.commit()
    except Exception as e:
        logger.warning("Failed to log Delivered events for batch %s: %s", batch_id, e)
        db.rollback()

    # Phase 4: Compute strength scores
    # Get user's average playtime for length fit calculation
    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id,
        UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    
    # Get user profile for questionnaire match
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    
    # Enrich each recommendation with strength score
    enriched_recs = []
    for rec in recs:
        # Calculate strength score
        strength_score, strength_factors_obj = calculate_strength_score(
            learned_score=rec.learned_score,
            content_score=rec.content_score,
            questionnaire_match=None,  # TODO: compute from user_profile.questionnaire_responses if available
            igdb_rating=rec.game.igdb_rating if rec.game else None,
            popularity_score=rec.game.popularity_score if rec.game else None,
            sentiment_score=None,  # TODO: compute from game reviews
            hltb_main=rec.game.hltb_main if rec.game else None,
            user_avg_playtime=user_avg_playtime_hours,
        )
        
        # Format factors for UI
        strength_factors_dict = format_strength_factors(strength_factors_obj)
        
        # Create enriched response
        rec_dict = {
            "id": rec.id,
            "steam_appid": rec.steam_appid,
            "name": rec.name,
            "header_image": rec.header_image,
            "score": rec.score,
            "als_score": rec.als_score,
            "content_score": rec.content_score,
            "learned_score": rec.learned_score,
            "using_learned_ranker": rec.using_learned_ranker,
            "diversity_badge": rec.diversity_badge,
            "diversity_score": rec.diversity_score,
            "strength_score": strength_score,
            "strength_factors": strength_factors_dict,
            "explanation_text": rec.explanation_text,
            "generated_at": rec.generated_at,
            "game": rec.game,
        }
        enriched_recs.append(RecommendationRead(**rec_dict))
    
    return enriched_recs


@router.post("/{steam_id}/discover/refresh")
def refresh_discover(steam_id: str, db: Session = Depends(get_db)):
    """Queue catalog ingest and HLTB enrichment so discover tab gets covers and playtimes. Idempotent."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        from tasks.sync_tasks import ingest_catalog_task, enrich_hltb_task
        ingest_catalog_task.delay()
        enrich_hltb_task.delay()
        return {"status": "queued", "message": "Catalog and HLTB refresh queued. Discover data will update in 1–2 minutes."}
    except Exception as e:
        logger.warning("Failed to queue discover refresh: %s", e)
        raise HTTPException(status_code=503, detail="Could not queue refresh. Is Celery running?")


@router.get("/{steam_id}/discover", response_model=list[DiscoverItemRead])
def get_discover_recommendations(steam_id: str, limit: int = 20, db: Session = Depends(get_db)):
    """Recommendations from the catalog (games not in the user's library). Live only — not persisted."""
    from recommender.hybrid import generate_discover_recommendations

    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    recs = generate_discover_recommendations(user, db, n=limit)
    
    # Lazy-load Steam tags for recommended games (non-fatal)
    try:
        from services.game_features import enrich_game_features
        rec_game_ids = [r["game_id"] for r in recs]
        games_no_tags = db.query(Game).filter(
            Game.id.in_(rec_game_ids),
            Game.steam_appid.isnot(None),
            Game.steam_tags.is_(None),
        ).all()
        if games_no_tags:
            logger.info("Lazy-loading Steam tags for %d discover recommendations", len(games_no_tags))
            for g in games_no_tags:
                try:
                    enrich_game_features(g, db)
                except Exception:
                    pass
    except Exception:
        logger.warning("Steam tags lazy-load for discover failed (non-fatal)")
    
    # Phase 4: Compute strength scores for discover recommendations
    # Get user's average playtime for length fit calculation
    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id,
        UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    
    out = []
    for r in recs:
        game = db.query(Game).filter(Game.id == r["game_id"]).first()
        
        # Calculate strength score
        strength_score, strength_factors_obj = calculate_strength_score(
            learned_score=r.get("learned_score"),
            content_score=r.get("content_score", 0.0),
            questionnaire_match=None,  # TODO: compute from user profile
            igdb_rating=game.igdb_rating if game else None,
            popularity_score=game.popularity_score if game else None,
            sentiment_score=None,  # TODO: compute from game reviews
            hltb_main=game.hltb_main if game else None,
            user_avg_playtime=user_avg_playtime_hours,
        )
        
        # Format factors for UI
        strength_factors_dict = format_strength_factors(strength_factors_obj)
        
        # Add strength fields to the response
        r["strength_score"] = strength_score
        r["strength_factors"] = strength_factors_dict
        
        out.append(DiscoverItemRead(**r, game=GameRead.model_validate(game) if game else None))
    return out


@router.get("/{steam_id}/discover/explanation/{game_id}")
def get_discover_explanation(steam_id: str, game_id: int, refresh: int = 0, db: Session = Depends(get_db)):
    """Generate 'Why you'd like this' for a discover game (by game_id). Works for catalog-only games (no Steam)."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    try:
        from llm.ollama_client import generate_explanation
        from models import UserGame
        from services.rag import retrieve_relevant_reviews

        top_rows = (
            db.query(Game, UserGame.playtime_minutes)
            .join(UserGame, UserGame.game_id == Game.id)
            .filter(UserGame.user_id == user.id, UserGame.playtime_minutes > 0)
            .order_by(UserGame.playtime_minutes.desc())
            .limit(8)
            .all()
        )
        top_played = [(g, mins) for g, mins in top_rows]
        fav_rows = (
            db.query(Game)
            .join(UserGame, UserGame.game_id == Game.id)
            .filter(UserGame.user_id == user.id, UserGame.is_favorite.is_(True))
            .all()
        )
        abandoned_rows = [
            (g, r)
            for g, r in (
                db.query(Game, UserGame.personal_rating)
                .join(UserGame, UserGame.game_id == Game.id)
                .filter(
                    UserGame.user_id == user.id,
                    UserGame.status.in_(["paused", "abandoned"]),
                )
                .all()
            )
        ]
        game_reviews = []
        if game.steam_appid is not None:
            game_reviews = retrieve_relevant_reviews(
                db=db,
                steam_appid=game.steam_appid,
                top_played=top_played,
                favorites=fav_rows,
            )
        explanation = generate_explanation(
            recommended_game=game,
            top_played=top_played,
            favorites=fav_rows,
            abandoned=abandoned_rows,
            game_reviews=game_reviews,
        )
    except Exception:
        explanation = f"Based on your library, {game.name} looks like a strong match for your taste."
    return {"explanation": explanation, "game_id": game_id}


@router.get("/{steam_id}/discover/wishlist", response_model=list[WishlistItemRead])
def get_wishlist(steam_id: str, db: Session = Depends(get_db)):
    """List discover games the user has pinned to their wishlist."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    rows = (
        db.query(UserWishlist)
        .options(joinedload(UserWishlist.game))
        .filter(UserWishlist.user_id == user.id)
        .all()
    )
    return [
        WishlistItemRead(game_id=w.game_id, steam_appid=w.game.steam_appid, name=w.game.name, header_image=w.game.header_image)
        for w in rows
    ]


@router.post("/{steam_id}/discover/wishlist/{game_id}")
def add_to_wishlist(steam_id: str, game_id: int, db: Session = Depends(get_db)):
    """Pin a discover game to the user's wishlist."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    existing = db.query(UserWishlist).filter(UserWishlist.user_id == user.id, UserWishlist.game_id == game_id).first()
    if existing:
        return {"status": "already_in_wishlist", "game_id": game_id}
    w = UserWishlist(user_id=user.id, game_id=game_id)
    db.add(w)
    db.commit()
    return {"status": "added", "game_id": game_id}


@router.delete("/{steam_id}/discover/wishlist/{game_id}")
def remove_from_wishlist(steam_id: str, game_id: int, db: Session = Depends(get_db)):
    """Remove a game from the user's wishlist."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    deleted = db.query(UserWishlist).filter(UserWishlist.user_id == user.id, UserWishlist.game_id == game_id).delete()
    db.commit()
    if not deleted:
        raise HTTPException(status_code=404, detail="Not in wishlist")
    return {"status": "removed", "game_id": game_id}


@router.post("/{steam_id}/refresh")
def refresh_recommendations(
    steam_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if steam_id in _refreshing:
        return {"status": "already_running", "steam_id": steam_id}

    background_tasks.add_task(_refresh_bg, steam_id)
    return {"status": "queued", "steam_id": steam_id}


@router.get("/{steam_id}/embedding-stats")
def get_embedding_stats(steam_id: str, db: Session = Depends(get_db)):
    """Get embedding coverage statistics for the user's library and recommendations."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Library games (owned/played)
    library_total = db.query(Game).join(UserGame, UserGame.game_id == Game.id).filter(UserGame.user_id == user.id).count()
    library_embedded = (
        db.query(Game)
        .join(UserGame, UserGame.game_id == Game.id)
        .filter(UserGame.user_id == user.id, Game.metadata_embedding.isnot(None))
        .count()
    )
    
    # Recently recommended games
    rec_total = db.query(Recommendation).filter(Recommendation.user_id == user.id).count()
    rec_embedded = (
        db.query(Recommendation)
        .join(Game, Recommendation.game_id == Game.id)
        .filter(Recommendation.user_id == user.id, Game.metadata_embedding.isnot(None))
        .count()
    )
    
    return {
        "library": {
            "total": library_total,
            "embedded": library_embedded,
            "coverage": round(library_embedded / library_total * 100, 1) if library_total > 0 else 0.0,
        },
        "recommendations": {
            "total": rec_total,
            "embedded": rec_embedded,
            "coverage": round(rec_embedded / rec_total * 100, 1) if rec_total > 0 else 0.0,
        },
    }


@router.get("/{steam_id}/refresh-status")
def refresh_status(steam_id: str, db: Session = Depends(get_db)):
    from models import Game
    igdb_enriched = db.query(Game).filter(Game.igdb_enriched_at.isnot(None)).count()
    igdb_total    = db.query(Game).count()
    return {
        "running": steam_id in _refreshing,
        "igdb_enriched": igdb_enriched,
        "igdb_total": igdb_total,
    }


def _refresh_bg(steam_id: str) -> None:
    import asyncio
    from database import SessionLocal
    from models import User, Game

    _refreshing.add(steam_id)
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.steam_id == steam_id).first()
        if not user:
            return

        # Step 1: Enrich unenriched games with IGDB before training the content model
        unenriched = db.query(Game).filter(Game.igdb_enriched_at.is_(None)).limit(60).all()
        if unenriched:
            logger.info("Enriching %d games with IGDB before recommendations for %s", len(unenriched), steam_id)
            try:
                from api.igdb import enrich_game
                for game in unenriched:
                    try:
                        asyncio.run(enrich_game(game, db))
                    except Exception:
                        pass
            except Exception:
                logger.warning("IGDB enrichment step failed (non-fatal)")

        # Step 2: Retrain models with fresh data
        from recommender.hybrid import retrain_models, generate_recommendations, save_recommendations
        try:
            retrain_models(db)
        except Exception:
            logger.warning("Model retraining failed for %s — using existing models", steam_id)

        # Step 3: Generate & save
        recs = generate_recommendations(user, db)
        if recs:
            save_recommendations(user, db, recs)
            logger.info("Recommendations refreshed for %s — %d recs", steam_id, len(recs))

            # Step 4: HLTB enrichment for generated recommendations (non-fatal)
            try:
                from api.hltb import enrich_game_hltb
                rec_appids = [r["steam_appid"] for r in recs]
                rec_games = db.query(Game).filter(
                    Game.steam_appid.in_(rec_appids),
                    Game.hltb_main.is_(None),
                ).all()
                if rec_games:
                    logger.info("Fetching HLTB data for %d recommended games", len(rec_games))
                    for g in rec_games[:20]:
                        try:
                            asyncio.run(enrich_game_hltb(g, db))
                        except Exception:
                            pass
            except Exception:
                logger.warning("HLTB enrichment for recs failed (non-fatal)")
            
            # Step 5: Steam tags enrichment for generated recommendations (non-fatal, lazy loading)
            try:
                from services.game_features import enrich_game_features
                rec_games_no_tags = db.query(Game).filter(
                    Game.steam_appid.in_(rec_appids),
                    Game.steam_tags.is_(None),
                ).all()
                if rec_games_no_tags:
                    logger.info("Fetching Steam tags for %d recommended games", len(rec_games_no_tags))
                    for g in rec_games_no_tags:
                        try:
                            enrich_game_features(g, db)
                        except Exception:
                            pass
            except Exception:
                logger.warning("Steam tags enrichment for recs failed (non-fatal)")
        else:
            igdb_count = db.query(Game).filter(Game.igdb_enriched_at.isnot(None)).count()
            logger.info(
                "No recommendations for %s — %d IGDB-enriched games available",
                steam_id, igdb_count,
            )
    except Exception:
        logger.exception("Recommendation refresh failed for %s", steam_id)
    finally:
        _refreshing.discard(steam_id)
        db.close()


@router.post("/{steam_id}/tracking/viewed")
def log_viewed_event(steam_id: str, payload: RecommendationViewedCreate, db: Session = Depends(get_db)):
    """
    Log that a recommendation card entered the viewport for ≥500ms.
    Idempotent: only logs once per delivered_id (UniqueConstraint).
    """
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Check if delivered_id exists
    delivered = db.query(RecommendationDelivered).filter(RecommendationDelivered.id == payload.delivered_id).first()
    if not delivered:
        raise HTTPException(status_code=404, detail="Delivered event not found")
    
    # Check if already logged (idempotent)
    existing = db.query(RecommendationViewed).filter(RecommendationViewed.delivered_id == payload.delivered_id).first()
    if existing:
        return {"status": "already_logged", "delivered_id": payload.delivered_id}
    
    viewed_event = RecommendationViewed(delivered_id=payload.delivered_id)
    db.add(viewed_event)
    try:
        db.commit()
        return {"status": "logged", "delivered_id": payload.delivered_id}
    except Exception as e:
        logger.error("Failed to log Viewed event for delivered_id %s: %s", payload.delivered_id, e)
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to log viewed event")


@router.post("/{steam_id}/tracking/interacted")
def log_interacted_event(steam_id: str, payload: RecommendationInteractedCreate, db: Session = Depends(get_db)):
    """
    Log user interaction with a recommendation card.
    Interaction types: click, dismiss, save.
    """
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Check if delivered_id exists
    delivered = db.query(RecommendationDelivered).filter(RecommendationDelivered.id == payload.delivered_id).first()
    if not delivered:
        raise HTTPException(status_code=404, detail="Delivered event not found")
    
    # Validate interaction_type
    valid_types = {"click", "dismiss", "save"}
    if payload.interaction_type not in valid_types:
        raise HTTPException(status_code=400, detail=f"Invalid interaction_type. Must be one of: {valid_types}")
    
    interacted_event = RecommendationInteracted(
        delivered_id=payload.delivered_id,
        interaction_type=payload.interaction_type,
    )
    db.add(interacted_event)
    try:
        db.commit()
        return {"status": "logged", "delivered_id": payload.delivered_id, "interaction_type": payload.interaction_type}
    except Exception as e:
        logger.error("Failed to log Interacted event for delivered_id %s: %s", payload.delivered_id, e)
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to log interacted event")


@router.get("/{steam_id}/{steam_appid}/explanation")
def get_explanation(steam_id: str, steam_appid: int, refresh: int = 0, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    rec = (
        db.query(Recommendation)
        .options(joinedload(Recommendation.game))
        .filter(Recommendation.user_id == user.id, Recommendation.steam_appid == steam_appid)
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Recommendation not found")

    if refresh:
        rec.explanation_text = None
        db.commit()

    if not rec.explanation_text:
        try:
            from llm.ollama_client import generate_explanation
            from models import UserGame, Game, GameReview

            # Top played with playtime
            top_rows = (
                db.query(Game, UserGame.playtime_minutes)
                .join(UserGame, UserGame.game_id == Game.id)
                .filter(UserGame.user_id == user.id, UserGame.playtime_minutes > 0)
                .order_by(UserGame.playtime_minutes.desc())
                .limit(8)
                .all()
            )
            top_played = [(g, mins) for g, mins in top_rows]

            # Favorites
            fav_rows = (
                db.query(Game)
                .join(UserGame, UserGame.game_id == Game.id)
                .filter(UserGame.user_id == user.id, UserGame.is_favorite.is_(True))
                .all()
            )

            # Abandoned / paused (include personal rating for context)
            # Explicitly unpack into Python tuples so ollama_client can use isinstance safely
            abandoned_rows = [
                (g, r) for g, r in (
                    db.query(Game, UserGame.personal_rating)
                    .join(UserGame, UserGame.game_id == Game.id)
                    .filter(
                        UserGame.user_id == user.id,
                        UserGame.status.in_(["paused", "abandoned"]),
                    )
                    .all()
                )
            ]

            # Retrieve reviews most semantically relevant to this player's taste
            from services.rag import retrieve_relevant_reviews
            game_reviews = retrieve_relevant_reviews(
                db=db,
                steam_appid=steam_appid,
                top_played=top_played,
                favorites=fav_rows,
            )

            explanation = generate_explanation(
                recommended_game=rec.game,
                top_played=top_played,
                favorites=fav_rows,
                abandoned=abandoned_rows,
                game_reviews=game_reviews,
            )
            rec.explanation_text = explanation
            db.commit()
        except Exception:
            rec.explanation_text = f"Based on your library, {rec.name} looks like a strong match for your taste."
            db.commit()

    return {"explanation": rec.explanation_text, "steam_appid": steam_appid}
