import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Body
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func, or_

import platforms
from config import get_settings
from database import get_db
from api.deps import current_steam_id
from api.steam import get_or_create_user_for_session
from models import User, Recommendation, UserWishlist, Game, RecommendationDelivered, RecommendationViewed, RecommendationInteracted, UserGame, UserProfile, RecommendationFeedback, SubscriptionCatalogEntry
from schemas import (
    RecommendationRead,
    DiscoverItemRead,
    ContinuePlayingItemRead,
    GameRead,
    RecommendationViewedCreate,
    RecommendationInteractedCreate,
    RecommendationFeedbackCreate,
    RecommendationFeedbackRead,
    FeedbackStatsRead,
    RecommendationQualityStats,
    RankerQualityStats,
    ComparisonQualityStats,
    ExplanationQualityStats,
    TasteProfileRead,
    RatingsSummaryRead,
    RatedReviewedGameEntry,
)
from services.outcome_tracking import record_strength_scores
from recommender.rec_strength import calculate_strength_score, format_strength_factors
from recommender.features import calculate_questionnaire_match_score
from services.taste_profile import (
    compute_feedback_stats,
    build_taste_profile_summary,
    build_ratings_summary,
    list_rated_reviewed_games,
)

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()

# Simple in-memory flag to avoid queuing the same job twice concurrently
_refreshing: set[str] = set()


@router.get("", response_model=list[RecommendationRead])
def get_recommendations(limit: int = 20, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    user = get_or_create_user_for_session(db, steam_id)

    # Get dismissed/disliked game IDs to filter them out — a disliked game
    # must not linger in an already-persisted batch either, same as dismiss.
    dismissed_game_ids = (
        db.query(RecommendationFeedback.game_id)
        .filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.feedback_type.in_(["dismiss", "dislike"]),
            RecommendationFeedback.removed_at.is_(None)
        )
        .all()
    )
    dismissed_ids = [row[0] for row in dismissed_game_ids]

    recs = (
        db.query(Recommendation)
        .options(joinedload(Recommendation.game))
        .filter(
            Recommendation.user_id == user.id,
            ~Recommendation.game_id.in_(dismissed_ids) if dismissed_ids else True
        )
        .order_by(Recommendation.score.desc())
        .limit(limit)
        .all()
    )

    # Phase 0A: Log RecommendationDelivered events — once per game per
    # actual regeneration (recs[0].generation_batch_id, shared by the whole
    # persisted batch), not once per page load. Falls back to a fresh id
    # only for rows saved before this column existed (nullable, no
    # backfill) so an old batch still gets logged at least once.
    #
    # Scoped per-game, not just per-batch: replace_disliked_recommendation
    # (hybrid.py) swaps a single fresh game into an EXISTING batch_id after
    # a dislike/dismiss, without minting a new one — a batch-existence-only
    # check would see the batch_id already has delivered rows and skip that
    # one new game forever, leaving it with no delivered_id to track against.
    batch_id = (recs[0].generation_batch_id if recs else None) or str(uuid.uuid4())
    already_delivered_game_ids = {
        row[0]
        for row in db.query(RecommendationDelivered.game_id)
        .filter(
            RecommendationDelivered.user_id == user.id,
            RecommendationDelivered.recommendation_batch_id == batch_id,
        )
        .all()
    } if recs and recs[0].generation_batch_id else set()

    if any(rec.game_id not in already_delivered_game_ids for rec in recs):
        for idx, rec in enumerate(recs, start=1):
            if rec.game_id in already_delivered_game_ids:
                continue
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

    # game_id -> delivered_id for this batch, so the frontend has something
    # to report view/interaction tracking events against — covers both the
    # just-inserted rows above and an already-delivered batch's existing ones.
    delivered_id_by_game: dict[int, int] = {
        row[0]: row[1]
        for row in db.query(RecommendationDelivered.game_id, RecommendationDelivered.id)
        .filter(
            RecommendationDelivered.user_id == user.id,
            RecommendationDelivered.recommendation_batch_id == batch_id,
        )
        .all()
    }

    # See specs/enhanced-recommendations.md Phase 4: compute strength scores
    # Get user's average playtime for length fit calculation
    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id,
        UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    
    # Get user profile for questionnaire match
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

    rec_game_ids = [rec.game_id for rec in recs]

    # Which of the user's linked platforms each game is owned on.
    platforms_by_game: dict[int, list[str]] = {
        ug.game_id: ug.platforms
        for ug in (
            db.query(UserGame)
            .options(joinedload(UserGame.sources))
            .filter(UserGame.user_id == user.id, UserGame.game_id.in_(rec_game_ids))
            .all()
        )
    }

    # Which subscription(s) ALSO grant access — informational, since a
    # library game is already owned regardless of subscription status.
    subscription_sources_by_game: dict[int, list[str]] = {}
    for entry in (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.game_id.in_(rec_game_ids),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        .all()
    ):
        subscription_sources_by_game.setdefault(entry.game_id, []).append(entry.source)

    # Enrich each recommendation with strength score
    enriched_recs = []
    strength_by_delivered: dict[int, float] = {}
    for rec in recs:
        # Calculate strength score
        strength_score, strength_factors_obj = calculate_strength_score(
            igdb_rating=rec.game.igdb_rating if rec.game else None,
            sentiment_score=rec.game.review_sentiment_score if rec.game else None,
            hltb_main=rec.game.hltb_main if rec.game else None,
            user_avg_playtime=user_avg_playtime_hours,
            questionnaire_match=calculate_questionnaire_match_score(
                user_profile.questionnaire_responses if user_profile else None,
                rec.game.genres if rec.game else [],
                rec.game.themes if rec.game else [],
                rec.game.game_modes if rec.game else [],
                game_hltb_main=rec.game.hltb_main if rec.game else None,
                game_steam_tags=rec.game.steam_tags if rec.game else None,
            ),
        )
        
        # Format factors for UI
        strength_factors_dict = format_strength_factors(strength_factors_obj)
        
        # Create enriched response
        rec_dict = {
            "id": rec.id,
            "game_id": rec.game_id,
            "steam_appid": rec.steam_appid,
            "name": rec.name,
            "header_image": rec.header_image,
            "score": rec.score,
            "als_score": rec.als_score,
            "content_score": rec.content_score,
            "learned_score": rec.learned_score,
            "novelty_score": rec.novelty_score,
            "quality_prior_score": rec.quality_prior_score,
            "using_learned_ranker": rec.using_learned_ranker,
            "diversity_badge": rec.diversity_badge,
            "diversity_score": rec.diversity_score,
            "strength_score": strength_score,
            "strength_factors": strength_factors_dict,
            "explanation_text": rec.explanation_text,
            "generated_at": rec.generated_at,
            "delivered_id": delivered_id_by_game.get(rec.game_id),
            "platforms": platforms_by_game.get(rec.game_id, []),
            "subscription_sources": subscription_sources_by_game.get(rec.game_id) or None,
            "game": rec.game,
        }
        if rec_dict["delivered_id"] is not None:
            strength_by_delivered[rec_dict["delivered_id"]] = strength_score
        enriched_recs.append(RecommendationRead(**rec_dict))

    record_strength_scores(db, strength_by_delivered)
    return enriched_recs


@router.post("/discover/refresh")
def refresh_discover(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Queue catalog ingest and HLTB enrichment so discover tab gets covers and playtimes. Idempotent."""
    user = get_or_create_user_for_session(db, steam_id)
    try:
        from tasks.sync_tasks import ingest_catalog_task, enrich_hltb_task
        ingest_catalog_task.delay()
        enrich_hltb_task.delay()
        return {"status": "queued", "message": "Catalog and HLTB refresh queued. Discover data will update in 1–2 minutes."}
    except Exception as e:
        logger.warning("Failed to queue discover refresh: %s", e)
        raise HTTPException(status_code=503, detail="Could not queue refresh. Is Celery running?")


# Discover/New-Releases run the full hybrid pipeline (candidate query, TF-IDF,
# per-candidate embedding/quality/learned-ranker scoring, MMR, diversity
# badges) synchronously and uncached on every GET — ~10-11s per call,
# the single most expensive request path in the app.
# Same Redis pattern as _continue_playing_redis/the stats cache; when Redis
# is unreachable (tests, no-Redis local setups) every call stays live, as
# before. 30-minute TTL — shorter than continue-playing's 24h since the
# candidate pool itself (not just per-user state) can move on the hourly
# embed/ingest tasks, longer than stats' 5 min since neither lane needs
# near-real-time freshness. See specs/enhanced-recommendations.md Phase 8.
_DISCOVER_CACHE_PREFIX = "discover:v1:"
_NEW_RELEASES_CACHE_PREFIX = "new_releases:v1:"
_UPCOMING_RELEASES_CACHE_PREFIX = "upcoming_releases:v1:"
_DISCOVER_CACHE_TTL = 30 * 60
_NEW_RELEASES_CACHE_TTL = 30 * 60
_UPCOMING_RELEASES_CACHE_TTL = 30 * 60


def _discover_redis():
    try:
        from services.redis_client import safe_redis_from_url

        return safe_redis_from_url(get_settings().redis_url, decode_responses=True)
    except Exception:
        return None


def _new_releases_redis():
    try:
        from services.redis_client import safe_redis_from_url

        return safe_redis_from_url(get_settings().redis_url, decode_responses=True)
    except Exception:
        return None


def _upcoming_releases_redis():
    try:
        from services.redis_client import safe_redis_from_url

        return safe_redis_from_url(get_settings().redis_url, decode_responses=True)
    except Exception:
        return None


def invalidate_discover_batches(user_id: int) -> None:
    """Drop the user's cached discover, new-releases, AND upcoming-releases
    batches — a status/hidden/favorite change, a sync completion, dismiss/
    interested feedback, or a profile/questionnaire update all affect the
    candidate pool or scoring for every one of these lanes identically, so
    one call site covers all three."""
    for redis_factory, prefix in (
        (_discover_redis, _DISCOVER_CACHE_PREFIX),
        (_new_releases_redis, _NEW_RELEASES_CACHE_PREFIX),
        (_upcoming_releases_redis, _UPCOMING_RELEASES_CACHE_PREFIX),
    ):
        rc = redis_factory()
        if not rc:
            continue
        try:
            keys = list(rc.scan_iter(match=f"{prefix}{user_id}:*"))
            if keys:
                rc.delete(*keys)
        except Exception:
            pass


@router.get("/discover", response_model=list[DiscoverItemRead])
def get_discover_recommendations(limit: int = 20, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Recommendations from the catalog (games not in the user's library).
    Not persisted as a Recommendation row — cache-backed per-user for up to
    30 minutes (see invalidate_discover_batches for what clears it early).
    Delivered-row logging only happens on a cache miss — a cache hit returns
    the same delivered_ids the miss already logged, never a duplicate batch."""
    from recommender.hybrid import generate_discover_recommendations

    user = get_or_create_user_for_session(db, steam_id)
    cache_key = f"{_DISCOVER_CACHE_PREFIX}{user.id}:{limit}"
    rc = _discover_redis()
    if rc:
        try:
            hit = rc.get(cache_key)
            if hit:
                return json.loads(hit)
        except Exception:
            pass

    recs = generate_discover_recommendations(user, db, n=limit)
    rec_game_ids = [r["game_id"] for r in recs]

    # Log a RecommendationDelivered row per game so the frontend has a
    # delivered_id to report view/interaction tracking against — unlike the
    # persisted library batch, discover has no stable batch identity to dedupe
    # against (it's regenerated live on every call), so every call is a real,
    # fresh delivery and gets logged as one.
    delivered_id_by_game: dict[int, int] = {}
    if recs:
        discover_batch_id = str(uuid.uuid4())
        for idx, r in enumerate(recs, start=1):
            db.add(RecommendationDelivered(
                user_id=user.id,
                game_id=r["game_id"],
                rank_position=idx,
                recommendation_batch_id=discover_batch_id,
                model_version="tfidf_v1",
                ranking_config_version="baseline_v1",
            ))
        try:
            db.commit()
            delivered_id_by_game = {
                row[0]: row[1]
                for row in db.query(RecommendationDelivered.game_id, RecommendationDelivered.id)
                .filter(
                    RecommendationDelivered.user_id == user.id,
                    RecommendationDelivered.recommendation_batch_id == discover_batch_id,
                )
                .all()
            }
        except Exception as e:
            logger.warning("Failed to log Delivered events for discover batch %s: %s", discover_batch_id, e)
            db.rollback()

    # Lazy-load Steam tags for recommended games (non-fatal). timeout=0: this
    # runs inline in a page load, so a caller waiting on a drained bucket
    # would add real latency here — skip immediately instead and let the
    # background batch (or opening the game itself) catch it later.
    try:
        from services.game_features import enrich_game_features
        from services.rate_limiter import RateLimitTimeout
        games_no_tags = db.query(Game).filter(
            Game.id.in_(rec_game_ids),
            Game.steam_appid.isnot(None),
            Game.steam_tags.is_(None),
        ).all()
        if games_no_tags:
            logger.info("Lazy-loading Steam tags for %d discover recommendations", len(games_no_tags))
            for g in games_no_tags:
                try:
                    enrich_game_features(g, db, timeout=0)
                except RateLimitTimeout:
                    break
                except Exception:
                    pass
    except Exception:
        logger.warning("Steam tags lazy-load for discover failed (non-fatal)")
    
    # See specs/enhanced-recommendations.md Phase 4: compute strength
    # scores for discover recommendations
    # Get user's average playtime for length fit calculation
    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id,
        UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

    # Which subscription(s) grant access to each recommended game — cheap,
    # bounded by the page of results being returned, not the whole catalog.
    subscription_sources_by_game: dict[int, list[str]] = {}
    for entry in (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.game_id.in_(rec_game_ids),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        .all()
    ):
        subscription_sources_by_game.setdefault(entry.game_id, []).append(entry.source)

    # One query for the whole batch instead of one per row below. Placed
    # here, after every db.commit() above (delivered-row logging, the
    # Steam-tags lazy-load) rather than right after rec_game_ids is known —
    # a commit expires every ORM object tied to this session, so fetching
    # earlier would have each game silently refetch itself one row at a
    # time the first time its attributes are read below anyway.
    games_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(rec_game_ids)).all()}

    out = []
    strength_by_delivered: dict[int, float] = {}
    for r in recs:
        game = games_by_id.get(r["game_id"])
        r["subscription_sources"] = subscription_sources_by_game.get(r["game_id"]) or None
        r["delivered_id"] = delivered_id_by_game.get(r["game_id"])

        # Calculate strength score
        strength_score, strength_factors_obj = calculate_strength_score(
            igdb_rating=game.igdb_rating if game else None,
            sentiment_score=game.review_sentiment_score if game else None,
            hltb_main=game.hltb_main if game else None,
            user_avg_playtime=user_avg_playtime_hours,
            questionnaire_match=calculate_questionnaire_match_score(
                user_profile.questionnaire_responses if user_profile else None,
                game.genres if game else [],
                game.themes if game else [],
                game.game_modes if game else [],
                game_hltb_main=game.hltb_main if game else None,
                game_steam_tags=game.steam_tags if game else None,
            ),
        )

        # Format factors for UI
        strength_factors_dict = format_strength_factors(strength_factors_obj)

        # Add strength fields to the response
        r["strength_score"] = strength_score
        if r.get("delivered_id") is not None:
            strength_by_delivered[r["delivered_id"]] = strength_score
        r["strength_factors"] = strength_factors_dict
        
        out.append(DiscoverItemRead(**r, game=GameRead.model_validate(game) if game else None))
    record_strength_scores(db, strength_by_delivered)
    if rc:
        try:
            rc.setex(cache_key, _DISCOVER_CACHE_TTL, json.dumps([i.model_dump(mode="json") for i in out]))
        except Exception:
            pass
    return out


@router.get("/new-releases", response_model=list[DiscoverItemRead])
def get_new_releases_recommendations(limit: int = 10, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Recently released games (see recommender.hybrid.get_new_releases_candidate_game_ids),
    ranked by the same hybrid scoring as discover. Not persisted as a
    Recommendation row — cache-backed per-user for up to 30 minutes (see
    invalidate_discover_batches for what clears it early).

    Wires delivered_id the same way discover does, in the same call — the
    frontend's DiscoverCard reads item.delivered_id unconditionally, and
    _repeat_delivery_penalties needs delivered rows to rotate the lane at
    all, or it would look frozen day to day. Delivery logging only happens
    on a cache miss — a cache hit returns the same delivered_ids the miss
    already logged, so it never mints a duplicate batch.
    """
    from recommender.hybrid import generate_new_releases_recommendations

    user = get_or_create_user_for_session(db, steam_id)
    cache_key = f"{_NEW_RELEASES_CACHE_PREFIX}{user.id}:{limit}"
    rc = _new_releases_redis()
    if rc:
        try:
            hit = rc.get(cache_key)
            if hit:
                return json.loads(hit)
        except Exception:
            pass

    recs = generate_new_releases_recommendations(user, db, n=limit)
    rec_game_ids = [r["game_id"] for r in recs]

    delivered_id_by_game: dict[int, int] = {}
    if recs:
        batch_id = str(uuid.uuid4())
        for idx, r in enumerate(recs, start=1):
            db.add(RecommendationDelivered(
                user_id=user.id,
                game_id=r["game_id"],
                rank_position=idx,
                recommendation_batch_id=batch_id,
                model_version="tfidf_v1",
                ranking_config_version="baseline_v1",
            ))
        try:
            db.commit()
            delivered_id_by_game = {
                row[0]: row[1]
                for row in db.query(RecommendationDelivered.game_id, RecommendationDelivered.id)
                .filter(
                    RecommendationDelivered.user_id == user.id,
                    RecommendationDelivered.recommendation_batch_id == batch_id,
                )
                .all()
            }
        except Exception as e:
            logger.warning("Failed to log Delivered events for new-releases batch %s: %s", batch_id, e)
            db.rollback()

    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id,
        UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

    subscription_sources_by_game: dict[int, list[str]] = {}
    for entry in (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.game_id.in_(rec_game_ids),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        .all()
    ):
        subscription_sources_by_game.setdefault(entry.game_id, []).append(entry.source)

    # One query for the whole batch instead of one per row below — placed
    # after the delivered-row commit above, since a commit expires every
    # ORM object tied to this session (see the matching comment in
    # get_discover_recommendations).
    games_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(rec_game_ids)).all()}

    out = []
    strength_by_delivered: dict[int, float] = {}
    for r in recs:
        game = games_by_id.get(r["game_id"])
        r["subscription_sources"] = subscription_sources_by_game.get(r["game_id"]) or None
        r["delivered_id"] = delivered_id_by_game.get(r["game_id"])

        strength_score, strength_factors_obj = calculate_strength_score(
            igdb_rating=game.igdb_rating if game else None,
            sentiment_score=game.review_sentiment_score if game else None,
            hltb_main=game.hltb_main if game else None,
            user_avg_playtime=user_avg_playtime_hours,
            questionnaire_match=calculate_questionnaire_match_score(
                user_profile.questionnaire_responses if user_profile else None,
                game.genres if game else [],
                game.themes if game else [],
                game.game_modes if game else [],
                game_hltb_main=game.hltb_main if game else None,
                game_steam_tags=game.steam_tags if game else None,
            ),
        )
        r["strength_score"] = strength_score
        if r.get("delivered_id") is not None:
            strength_by_delivered[r["delivered_id"]] = strength_score
        r["strength_factors"] = format_strength_factors(strength_factors_obj)

        out.append(DiscoverItemRead(**r, game=GameRead.model_validate(game) if game else None))
    record_strength_scores(db, strength_by_delivered)
    if rc:
        try:
            rc.setex(cache_key, _NEW_RELEASES_CACHE_TTL, json.dumps([i.model_dump(mode="json") for i in out]))
        except Exception:
            pass
    return out


@router.get("/upcoming-releases", response_model=list[DiscoverItemRead])
def get_upcoming_releases_recommendations(limit: int = 30, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Not-yet-released games matching this user's taste (see
    recommender.hybrid.get_upcoming_releases_candidate_game_ids),
    chronologically ordered by release date — "Coming Soon". Mirrors
    /new-releases closely (same caching shape, same delivered_id wiring),
    with one real difference: RecommendationDelivered rows here are
    stamped with UPCOMING_RELEASES_DELIVERY_CONTEXT, keeping this lane's
    rotation isolated from discover/new-releases' shared, un-contextualized
    stream (see generate_upcoming_releases_recommendations' own docstring
    for why that isolation matters here specifically).
    """
    from recommender.hybrid import generate_upcoming_releases_recommendations, UPCOMING_RELEASES_DELIVERY_CONTEXT

    user = get_or_create_user_for_session(db, steam_id)
    cache_key = f"{_UPCOMING_RELEASES_CACHE_PREFIX}{user.id}:{limit}"
    rc = _upcoming_releases_redis()
    if rc:
        try:
            hit = rc.get(cache_key)
            if hit:
                return json.loads(hit)
        except Exception:
            pass

    recs = generate_upcoming_releases_recommendations(user, db, n=limit)
    rec_game_ids = [r["game_id"] for r in recs]

    delivered_id_by_game: dict[int, int] = {}
    if recs:
        batch_id = str(uuid.uuid4())
        for idx, r in enumerate(recs, start=1):
            db.add(RecommendationDelivered(
                user_id=user.id,
                game_id=r["game_id"],
                rank_position=idx,
                recommendation_batch_id=batch_id,
                model_version="tfidf_v1",
                ranking_config_version="baseline_v1",
                context=UPCOMING_RELEASES_DELIVERY_CONTEXT,
            ))
        try:
            db.commit()
            delivered_id_by_game = {
                row[0]: row[1]
                for row in db.query(RecommendationDelivered.game_id, RecommendationDelivered.id)
                .filter(
                    RecommendationDelivered.user_id == user.id,
                    RecommendationDelivered.recommendation_batch_id == batch_id,
                )
                .all()
            }
        except Exception as e:
            logger.warning("Failed to log Delivered events for upcoming-releases batch %s: %s", batch_id, e)
            db.rollback()

    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id,
        UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

    subscription_sources_by_game: dict[int, list[str]] = {}
    for entry in (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.game_id.in_(rec_game_ids),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        .all()
    ):
        subscription_sources_by_game.setdefault(entry.game_id, []).append(entry.source)

    games_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(rec_game_ids)).all()}

    out = []
    strength_by_delivered: dict[int, float] = {}
    for r in recs:
        game = games_by_id.get(r["game_id"])
        r["subscription_sources"] = subscription_sources_by_game.get(r["game_id"]) or None
        r["delivered_id"] = delivered_id_by_game.get(r["game_id"])

        strength_score, strength_factors_obj = calculate_strength_score(
            igdb_rating=game.igdb_rating if game else None,
            sentiment_score=game.review_sentiment_score if game else None,
            hltb_main=game.hltb_main if game else None,
            user_avg_playtime=user_avg_playtime_hours,
            questionnaire_match=calculate_questionnaire_match_score(
                user_profile.questionnaire_responses if user_profile else None,
                game.genres if game else [],
                game.themes if game else [],
                game.game_modes if game else [],
                game_hltb_main=game.hltb_main if game else None,
                game_steam_tags=game.steam_tags if game else None,
            ),
        )
        r["strength_score"] = strength_score
        if r.get("delivered_id") is not None:
            strength_by_delivered[r["delivered_id"]] = strength_score
        r["strength_factors"] = format_strength_factors(strength_factors_obj)

        out.append(DiscoverItemRead(**r, game=GameRead.model_validate(game) if game else None))
    record_strength_scores(db, strength_by_delivered)
    if rc:
        try:
            rc.setex(cache_key, _UPCOMING_RELEASES_CACHE_TTL, json.dumps([i.model_dump(mode="json") for i in out]))
        except Exception:
            pass
    return out


@router.get("/discover/explanation/{game_id}")
def get_discover_explanation(game_id: int, refresh: int = 0, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Generate 'Why you'd like this' for a discover game (by game_id). Works for catalog-only games (no Steam)."""
    user = get_or_create_user_for_session(db, steam_id)
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    try:
        from llm.ollama_client import generate_grounded_explanation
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

        # Same grounding the persisted-recommendation explanation gets
        # (below) — this endpoint backs the Discover page's own "Why
        # you'd like this" button and was missing it entirely, always
        # falling back to the generic top_played/favorites/abandoned lists.
        most_similar_to = []
        try:
            from recommender.hybrid import get_seed_game_ids, most_similar_seed_games_blended

            seed_ids = get_seed_game_ids(user, db)
            similar_pairs = most_similar_seed_games_blended(db, game.id, seed_ids, top_n=2)
            if similar_pairs:
                similar_ids = [gid for gid, _ in similar_pairs]
                rows_by_id = {
                    g.id: (g, mins) for g, mins in (
                        db.query(Game, UserGame.playtime_minutes)
                        .join(UserGame, UserGame.game_id == Game.id)
                        .filter(UserGame.user_id == user.id, Game.id.in_(similar_ids))
                        .all()
                    )
                }
                most_similar_to = [rows_by_id[gid] for gid, _ in similar_pairs if gid in rows_by_id]
        except Exception:
            logger.warning("Could not compute most-similar seed games (non-fatal)", exc_info=True)

        user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

        grounded = generate_grounded_explanation(
            recommended_game=game,
            top_played=top_played,
            favorites=fav_rows,
            abandoned=abandoned_rows,
            game_reviews=game_reviews,
            most_similar_to=most_similar_to,
            taste_description=user_profile.taste_description if user_profile else None,
        )
        explanation = grounded.text
        # Discover explanations are live, not persisted (no Recommendation
        # row to attach a score to) — logged for visibility rather than
        # silently discarded.
        logger.info(
            "Discover explanation grounding for game %s: score=%.4f dropped=%d/%d",
            game_id, grounded.grounding_score, grounded.sentences_dropped, grounded.sentences_total,
        )
    except Exception:
        explanation = f"Based on your library, {game.name} looks like a strong match for your taste."
    return {"explanation": explanation, "game_id": game_id}


@router.get("/discover/wishlist", response_model=list[DiscoverItemRead])
def get_wishlist(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """List discover games the user has pinned to their wishlist (same payload shape as discover, with scores)."""
    from recommender.hybrid import score_wishlist_discover_games

    user = get_or_create_user_for_session(db, steam_id)
    rows = (
        db.query(UserWishlist)
        .options(joinedload(UserWishlist.game))
        .filter(UserWishlist.user_id == user.id)
        .order_by(UserWishlist.created_at.desc())
        .all()
    )
    game_ids = [w.game_id for w in rows]
    scored = score_wishlist_discover_games(user, db, game_ids)
    rec_by_id = {r["game_id"]: r for r in scored}

    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id,
        UserGame.playtime_minutes > 0,
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

    out: list[DiscoverItemRead] = []
    for w in rows:
        game = w.game
        if not game:
            continue
        r = rec_by_id.get(w.game_id)
        if r is None:
            r = {
                "game_id": game.id,
                "steam_appid": game.steam_appid,
                "name": game.name,
                "header_image": game.header_image,
                "score": 0.0,
                "als_score": 0.0,
                "content_score": 0.0,
                "learned_score": None,
                "using_learned_ranker": None,
                "diversity_badge": None,
                "diversity_score": None,
            }
        strength_score, strength_factors_obj = calculate_strength_score(
            igdb_rating=game.igdb_rating,
            sentiment_score=game.review_sentiment_score,
            hltb_main=game.hltb_main,
            questionnaire_match=calculate_questionnaire_match_score(
                user_profile.questionnaire_responses if user_profile else None,
                game.genres or [],
                game.themes or [],
                game.game_modes or [],
                game_hltb_main=game.hltb_main,
                game_steam_tags=game.steam_tags,
            ),
            user_avg_playtime=user_avg_playtime_hours,
        )
        strength_factors_dict = format_strength_factors(strength_factors_obj)
        r = {
            **r,
            "strength_score": strength_score,
            "strength_factors": strength_factors_dict,
            "intended_platform": w.intended_platform,
        }
        out.append(DiscoverItemRead(**r, game=GameRead.model_validate(game) if game else None))
    return out


@router.post("/discover/wishlist/{game_id}")
def add_to_wishlist(game_id: int, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Pin a discover game to the user's wishlist."""
    user = get_or_create_user_for_session(db, steam_id)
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


@router.delete("/discover/wishlist/{game_id}")
def remove_from_wishlist(game_id: int, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Remove a game from the user's wishlist."""
    user = get_or_create_user_for_session(db, steam_id)
    deleted = db.query(UserWishlist).filter(UserWishlist.user_id == user.id, UserWishlist.game_id == game_id).delete()
    db.commit()
    if not deleted:
        raise HTTPException(status_code=404, detail="Not in wishlist")
    return {"status": "removed", "game_id": game_id}


@router.patch("/discover/wishlist/{game_id}/platform")
def set_wishlist_platform(
    game_id: int,
    platform: str | None = Body(None, embed=True),
    db: Session = Depends(get_db),
    steam_id: str = Depends(current_steam_id),
):
    """Set (or clear, with platform=null) which platform the user intends
    to play a wishlisted game on once they get it. Deliberately its own
    endpoint rather than a body param on add_to_wishlist — every
    add-to-wishlist click across the app must stay instant, never
    interrupted by a platform picker."""
    user = get_or_create_user_for_session(db, steam_id)
    if platform is not None:
        if platform == platforms.PLAYSTATION:
            raise HTTPException(
                status_code=400,
                detail="Pick a specific platform (PS5, PS4, ...), not generic PlayStation.",
            )
        if not platforms.is_valid_source(platform):
            raise HTTPException(status_code=400, detail=f"Unrecognized platform: {platform!r}")
    w = db.query(UserWishlist).filter(UserWishlist.user_id == user.id, UserWishlist.game_id == game_id).first()
    if w is None:
        raise HTTPException(status_code=404, detail="Not in wishlist")
    w.intended_platform = platform
    db.commit()
    return {"game_id": game_id, "intended_platform": platform}


# The lane's current batch, per user — regenerated only on an explicit
# refresh (or after the TTL). Without this, every visit to the tab
# re-ranks and mints a new delivery batch, so the list changes each time
# the user leaves the page and comes back — rotation is meant to answer
# the Refresh button, not navigation.
# Same Redis pattern as the stats cache (api/stats.py); when Redis is
# unreachable (tests, no-Redis local setups) every call is live, as before.
_CONTINUE_PLAYING_CACHE_PREFIX = "continue_playing:v1:"
_CONTINUE_PLAYING_CACHE_TTL = 24 * 60 * 60


def _continue_playing_redis():
    try:
        from services.redis_client import safe_redis_from_url

        return safe_redis_from_url(get_settings().redis_url, decode_responses=True)
    except Exception:
        return None


def invalidate_continue_playing_batch(user_id: int) -> None:
    """Drop the user's cached batch — called when a library status changes
    (e.g. "Finished it? Mark as played" on the card), so a game the user
    just marked finished doesn't come back from the cache on the next visit."""
    rc = _continue_playing_redis()
    if not rc:
        return
    try:
        keys = list(rc.scan_iter(match=f"{_CONTINUE_PLAYING_CACHE_PREFIX}{user_id}:*"))
        if keys:
            rc.delete(*keys)
    except Exception:
        pass


@router.get("/continue-playing", response_model=list[ContinuePlayingItemRead])
def get_continue_playing(
    limit: int = 10, refresh: int = 0, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)
):
    """"Playing" games that have gone quiet a while and still match the player's
    taste. A cached batch per user: the same list until the Refresh button
    (`refresh=1`) or the cache TTL asks for a new one."""
    from recommender.hybrid import get_continue_playing_recommendations, CONTINUE_PLAYING_CONTEXT

    user = get_or_create_user_for_session(db, steam_id)
    cache_key = f"{_CONTINUE_PLAYING_CACHE_PREFIX}{user.id}:{limit}"
    rc = _continue_playing_redis()
    if rc and not refresh:
        try:
            hit = rc.get(cache_key)
            if hit:
                return json.loads(hit)
        except Exception:
            pass

    recs = get_continue_playing_recommendations(user, db, n=limit)
    rec_game_ids = [r["game_id"] for r in recs]

    # Log a RecommendationDelivered row per game, stamped with this lane's
    # own context — _repeat_delivery_penalties needs delivery history to
    # rotate the lane at all (with none, the same ten games come back on
    # every visit), and the context keeps that history out of
    # the other lanes' rotation window. Same shape as the discover block.
    delivered_id_by_game: dict[int, int] = {}
    if recs:
        batch_id = str(uuid.uuid4())
        for idx, r in enumerate(recs, start=1):
            db.add(RecommendationDelivered(
                user_id=user.id,
                game_id=r["game_id"],
                rank_position=idx,
                recommendation_batch_id=batch_id,
                model_version="tfidf_v1",
                ranking_config_version="continue_playing_v2",
                context=CONTINUE_PLAYING_CONTEXT,
            ))
        try:
            db.commit()
            delivered_id_by_game = {
                row[0]: row[1]
                for row in db.query(RecommendationDelivered.game_id, RecommendationDelivered.id)
                .filter(
                    RecommendationDelivered.user_id == user.id,
                    RecommendationDelivered.recommendation_batch_id == batch_id,
                )
                .all()
            }
        except Exception as e:
            logger.warning("Failed to log Delivered events for continue-playing batch %s: %s", batch_id, e)
            db.rollback()
    for r in recs:
        r["delivered_id"] = delivered_id_by_game.get(r["game_id"])

    games_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(rec_game_ids)).all()}

    user_games_by_id: dict[int, UserGame] = {
        ug.game_id: ug
        for ug in (
            db.query(UserGame)
            .options(joinedload(UserGame.sources))
            .filter(UserGame.user_id == user.id, UserGame.game_id.in_(rec_game_ids))
            .all()
        )
    }
    platforms_by_game: dict[int, list[str]] = {gid: ug.platforms for gid, ug in user_games_by_id.items()}

    # The same computed reasons the nudge is built from, as card chips —
    # no review retrieval here (that's per-explanation cost), so the chips
    # are progress/taste-match/quality/preference/length only.
    from recommender.nudge_inputs import build_reasons_for_user_game
    from services.completion import completion_signal

    for r in recs:
        game = games_by_id.get(r["game_id"])
        ug = user_games_by_id.get(r["game_id"])
        r["reason_chips"] = []
        if game is None or ug is None:
            continue
        try:
            signal = completion_signal(
                playtime_minutes=ug.playtime_minutes,
                sources=ug.sources,
                achievement_count=ug.achievement_count or 0,
                achievement_unlocked=ug.achievement_unlocked or 0,
                hltb_main=game.hltb_main,
            )
            reasons, _ = build_reasons_for_user_game(user, db, game, ug, completion=signal, include_reviews=False)
            r["reason_chips"] = [reason.chip for reason in reasons if reason.chip][:3]
        except Exception:
            logger.warning("Could not build reason chips for continue-playing game %s", r["game_id"], exc_info=True)

    subscription_sources_by_game: dict[int, list[str]] = {}
    for entry in (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.game_id.in_(rec_game_ids),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        .all()
    ):
        subscription_sources_by_game.setdefault(entry.game_id, []).append(entry.source)

    items = [
        ContinuePlayingItemRead(
            **r,
            platforms=platforms_by_game.get(r["game_id"], []),
            subscription_sources=subscription_sources_by_game.get(r["game_id"]) or None,
            game=GameRead.model_validate(games_by_id[r["game_id"]]),
        )
        for r in recs
        if r["game_id"] in games_by_id
    ]
    if rc:
        try:
            rc.setex(cache_key, _CONTINUE_PLAYING_CACHE_TTL, json.dumps([i.model_dump(mode="json") for i in items]))
        except Exception:
            pass
    return items


@router.get("/continue-playing/{game_id}/explanation")
async def get_continue_playing_explanation(
    game_id: int, refresh: int = 0, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)
):
    """AI-generated nudge to resume a stale 'playing' game. Live only — not persisted, same as /discover/explanation."""
    user = get_or_create_user_for_session(db, steam_id)
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    ug = db.query(UserGame).filter(UserGame.user_id == user.id, UserGame.game_id == game_id).first()
    if not ug or not ug.last_played:
        raise HTTPException(status_code=404, detail="No play history for this game")

    days_since_played = (datetime.now(timezone.utc) - ug.last_played.replace(tzinfo=timezone.utc)).days

    # Per-achievement/trophy detail (name, description, unlock state) —
    # fetched lazily here, only for the specific game actually being
    # explained, never backfilled for the whole library (real per-call cost
    # on Steam/PSN — see services/achievement_detail.py). Not yet cited by
    # the nudge text itself (a later, separate change) — this keeps the
    # table populated and warm for when it is, and is safe to ship on its
    # own: a fetch failure here never blocks the explanation below.
    from services import achievement_detail
    for source in ug.sources:
        if achievement_detail.needs_fetch(source):
            await achievement_detail.fetch_and_persist_achievement_detail(db, source, steam_id=steam_id)
    db.commit()

    # Computed before the try block so a real per-game completion fact is
    # still available to the fallback below even if a later step (the
    # comparison-strength lookup, the LLM call itself) fails.
    from services.completion import completion_signal
    signal = completion_signal(
        playtime_minutes=ug.playtime_minutes,
        sources=ug.sources,
        achievement_count=ug.achievement_count or 0,
        achievement_unlocked=ug.achievement_unlocked or 0,
        hltb_main=game.hltb_main,
    )
    if signal.kind == "achievements":
        # The same "richest source" a game owned on multiple platforms
        # resolves to inside completion_signal() itself — re-derived here
        # since that helper stays DB-free by design (see its own
        # docstring) and has no way to hand back which source it picked.
        from models import UserGameAchievement
        from dataclasses import replace

        richest_source_id, richest_total = None, -1
        for source in ug.sources:
            source_total = source.achievements_total or 0
            if source_total > richest_total:
                richest_source_id, richest_total = source.id, source_total
        if richest_source_id is not None:
            locked = (
                db.query(UserGameAchievement)
                .filter(
                    UserGameAchievement.user_game_source_id == richest_source_id,
                    UserGameAchievement.unlocked.is_(False),
                )
                .order_by(UserGameAchievement.id)
                .first()
            )
            if locked and locked.name:
                signal = replace(signal, next_locked_achievement_name=locked.name)

    staleness_label = f"{days_since_played} days" if days_since_played < 60 else f"{round(days_since_played / 30)} months"
    reasons: list = []
    try:
        from llm.ollama_client import generate_continue_playing_nudge
        from recommender.nudge_inputs import build_reasons_for_user_game

        # See specs/enhanced-recommendations.md Phase 7 Round 3: the
        # reasons are computed here, from real data, and the
        # model only phrases them — see services/nudge_reasons.py. The
        # strong-comparison gate (the original non-sequitur fix) lives in
        # build_comparison_seeds now.
        reasons, named_games = build_reasons_for_user_game(
            user, db, game, ug, completion=signal, include_reviews=True,
        )
        user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

        # generate_continue_playing_nudge is a plain sync function wrapping
        # a blocking Ollama HTTP call. Every sibling explanation route is a
        # plain `def`, which Starlette automatically threadpools — but this
        # route is `async def` (it genuinely awaits fetch_and_persist_
        # achievement_detail above), so calling a blocking function directly
        # here would block the event loop itself, worse than the siblings'
        # already-correct threadpooling. asyncio.to_thread gets the same
        # off-event-loop behavior without giving up the real await above.
        explanation = await asyncio.to_thread(
            generate_continue_playing_nudge,
            game=game,
            playtime_minutes=ug.playtime_minutes,
            days_since_played=days_since_played,
            reasons=reasons,
            named_games=named_games,
            completion=signal,
            status=ug.status,
            taste_description=user_profile.taste_description if user_profile else None,
        )
    except Exception:
        logger.warning("Could not generate continue-playing nudge for game %s", game_id, exc_info=True)
        from services.nudge_reasons import render_nudge_fallback

        explanation = render_nudge_fallback(game.name, reasons, status=ug.status, staleness_label=staleness_label)

    return {"explanation": explanation, "game_id": game_id}


@router.post("/refresh")
def refresh_recommendations(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    steam_id: str = Depends(current_steam_id),
):
    user = get_or_create_user_for_session(db, steam_id)

    if steam_id in _refreshing:
        return {"status": "already_running", "steam_id": steam_id}

    background_tasks.add_task(_refresh_bg, steam_id)
    return {"status": "queued", "steam_id": steam_id}


@router.get("/embedding-stats")
def get_embedding_stats(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Get embedding coverage statistics for the user's library and recommendations."""
    user = get_or_create_user_for_session(db, steam_id)
    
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


@router.get("/refresh-status")
def refresh_status(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    from models import Game
    igdb_enriched = db.query(Game).filter(Game.igdb_enriched_at.isnot(None)).count()
    igdb_total    = db.query(Game).count()

    # Community-tag enrichment (Souls-like, Roguelike, Difficult, ...) runs
    # as a separate periodic background job, not blocking this refresh —
    # exposed here so the UI can show it's happening rather than leaving it
    # silent. Scoped to this user's own library, not the whole catalog: the
    # periodic job only expands to catalog games once the library is done,
    # so a catalog-wide total would read as permanently incomplete.
    user = get_or_create_user_for_session(db, steam_id)
    library_games_query = db.query(Game).join(UserGame, UserGame.game_id == Game.id).filter(
        UserGame.user_id == user.id
    )
    steam_tags_enriched = library_games_query.filter(Game.steam_tags.isnot(None)).count()
    steam_tags_total = library_games_query.count()

    return {
        "running": steam_id in _refreshing,
        "igdb_enriched": igdb_enriched,
        "igdb_total": igdb_total,
        "steam_tags_enriched": steam_tags_enriched,
        "steam_tags_total": steam_tags_total,
    }


def _refresh_bg(steam_id: str) -> None:
    import asyncio
    from database import SessionLocal
    from models import Game
    from services.rate_limiter import RateLimitTimeout

    _refreshing.add(steam_id)
    db = SessionLocal()
    try:
        user = get_or_create_user_for_session(db, steam_id)

        # Step 1: Enrich unenriched games with IGDB before training the content model
        unenriched = db.query(Game).filter(Game.igdb_enriched_at.is_(None)).limit(60).all()
        if unenriched:
            logger.info("Enriching %d games with IGDB before recommendations for %s", len(unenriched), steam_id)
            try:
                from api.igdb import enrich_game
                for game in unenriched:
                    try:
                        asyncio.run(enrich_game(game, db))
                    except RateLimitTimeout:
                        break
                    except Exception:
                        pass
            except Exception:
                logger.warning("IGDB enrichment step failed (non-fatal)")

        # Step 2: Retrain models with fresh data
        from recommender.hybrid import retrain_models, generate_recommendations, save_recommendations
        try:
            retrain_models(db, trigger="manual_refresh")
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
                        except RateLimitTimeout:
                            break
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
                        except RateLimitTimeout:
                            break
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


@router.post("/outcomes/measure")
def measure_recommendation_outcomes(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Measure what the current user did with past recommendations (played within
    7 days, finished within 30 days). Safe to call repeatedly: finished
    measurements are skipped and open windows stay unknown.
    """
    from services.outcome_tracking import measure_outcomes

    user = get_or_create_user_for_session(db, steam_id)
    return measure_outcomes(db, user_id=user.id)


@router.post("/outcomes/calibrate")
def calibrate_recommendation_strength(include_chat: bool = False, db: Session = Depends(get_db),
                                      steam_id: str = Depends(current_steam_id)):
    """
    Fit how strength relates to real outcomes (played within 7 days). Reports
    insufficient_data until enough measured recommendations exist. Chat picks
    are left out of the fit unless include_chat is true; the result always
    reports Discover, chat and all rows side by side.
    """
    from services.outcome_tracking import calibrate

    user = get_or_create_user_for_session(db, steam_id)
    return calibrate(db, user.id, include_chat=include_chat)


@router.get("/outcomes/stats")
def get_outcome_stats(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Hit rates for recommendations whose outcome window has an answer."""
    from services.outcome_tracking import outcome_stats

    user = get_or_create_user_for_session(db, steam_id)
    return outcome_stats(db, user.id)


@router.post("/tracking/viewed")
def log_viewed_event(payload: RecommendationViewedCreate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Log that a recommendation card entered the viewport for ≥500ms.
    Idempotent: only logs once per delivered_id (UniqueConstraint).
    """
    user = get_or_create_user_for_session(db, steam_id)
    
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


@router.post("/tracking/interacted")
def log_interacted_event(payload: RecommendationInteractedCreate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Log user interaction with a recommendation card.
    Interaction types: click, dismiss, save.
    """
    user = get_or_create_user_for_session(db, steam_id)
    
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
        from services.retrain_trigger import record_interaction
        _fire_retrain_if_signal_threshold_crossed(record_interaction(settings.redis_url))
        return {"status": "logged", "delivered_id": payload.delivered_id, "interaction_type": payload.interaction_type}
    except Exception as e:
        logger.error("Failed to log Interacted event for delivered_id %s: %s", payload.delivered_id, e)
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to log interacted event")


@router.get("/game/{game_id}/explanation")
def get_explanation(
    game_id: int, refresh: int = 0, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    user = get_or_create_user_for_session(db, steam_id)

    rec = (
        db.query(Recommendation)
        .options(joinedload(Recommendation.game))
        .filter(Recommendation.user_id == user.id, Recommendation.game_id == game_id)
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Recommendation not found")

    if refresh:
        rec.explanation_text = None
        db.commit()

    if not rec.explanation_text:
        try:
            from llm.ollama_client import generate_grounded_explanation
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
                steam_appid=rec.steam_appid,
                top_played=top_played,
                favorites=fav_rows,
            )

            # Which of the player's own games this specific candidate is most
            # similar to (pairwise, not the averaged taste profile) — grounds
            # the explanation in the actual reason THIS game was picked,
            # instead of the same fixed top_played/favorites list every
            # recommendation's explanation otherwise draws from.
            most_similar_to = []
            try:
                from recommender.hybrid import get_seed_game_ids, most_similar_seed_games_blended

                seed_ids = get_seed_game_ids(user, db)
                similar_pairs = most_similar_seed_games_blended(db, rec.game_id, seed_ids, top_n=2)
                if similar_pairs:
                    similar_ids = [gid for gid, _ in similar_pairs]
                    rows_by_id = {
                        g.id: (g, mins) for g, mins in (
                            db.query(Game, UserGame.playtime_minutes)
                            .join(UserGame, UserGame.game_id == Game.id)
                            .filter(UserGame.user_id == user.id, Game.id.in_(similar_ids))
                            .all()
                        )
                    }
                    most_similar_to = [rows_by_id[gid] for gid, _ in similar_pairs if gid in rows_by_id]
            except Exception:
                logger.warning("Could not compute most-similar seed games (non-fatal)", exc_info=True)

            user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

            grounded = generate_grounded_explanation(
                recommended_game=rec.game,
                top_played=top_played,
                favorites=fav_rows,
                abandoned=abandoned_rows,
                game_reviews=game_reviews,
                most_similar_to=most_similar_to,
                taste_description=user_profile.taste_description if user_profile else None,
            )
            rec.explanation_text = grounded.text
            rec.explanation_grounding_score = grounded.grounding_score
            db.commit()
        except Exception:
            rec.explanation_text = f"Based on your library, {rec.name} looks like a strong match for your taste."
            db.commit()

    return {"explanation": rec.explanation_text, "steam_appid": rec.steam_appid}


# --- Explicit Feedback Endpoints (Phase 0A-v2) ---

def _fire_retrain_if_signal_threshold_crossed(threshold_crossed: bool):
    """retrain_trigger.record_*() returns True exactly on the one call that
    crosses its threshold — fire the same retrain the weekly cron would,
    just earlier, now that there's real signal to learn from."""
    if threshold_crossed:
        from tasks.sync_tasks import retrain_models_task
        retrain_models_task.delay(trigger="feedback_signal")


@router.post("/feedback", response_model=RecommendationFeedbackRead)
def give_feedback(
    feedback: RecommendationFeedbackCreate,
    db: Session = Depends(get_db),
    steam_id: str = Depends(current_steam_id),
):
    """
    Give or update explicit feedback (like/dislike/dismiss) on a
    recommendation. like and dislike are mutually exclusive opinions —
    submitting one replaces the other in place. dismiss ("don't show me
    this again") is a separate axis and coexists with either: liking a
    game and later dismissing a duplicate/wrong-edition listing of it
    must not erase the like (it did, before the unique constraint widened
    to (user_id, game_id, feedback_type) in 0049).
    """
    user = get_or_create_user_for_session(db, steam_id)

    # Validate feedback_type
    if feedback.feedback_type not in ['like', 'dislike', 'dismiss']:
        raise HTTPException(status_code=400, detail="feedback_type must be 'like', 'dislike', or 'dismiss'")

    # Check if game exists
    game = db.query(Game).filter(Game.id == feedback.game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    if feedback.feedback_type in ("like", "dislike"):
        existing_type_filter = RecommendationFeedback.feedback_type.in_(["like", "dislike"])
    else:
        existing_type_filter = RecommendationFeedback.feedback_type == feedback.feedback_type

    # Check for existing feedback of the same axis (including soft-deleted)
    existing = db.query(RecommendationFeedback).filter(
        RecommendationFeedback.user_id == user.id,
        RecommendationFeedback.game_id == feedback.game_id,
        existing_type_filter,
    ).first()

    if existing:
        # Update existing feedback
        existing.feedback_type = feedback.feedback_type
        existing.recommendation_id = feedback.recommendation_id
        existing.rank_position = feedback.rank_position
        existing.removed_at = None  # Un-soft-delete if it was removed
        existing.created_at = datetime.now(timezone.utc)  # Update timestamp
        db.commit()
        db.refresh(existing)
        logger.info(f"Updated feedback for user {steam_id} on game {feedback.game_id}: {feedback.feedback_type}")
        if feedback.feedback_type in ("dislike", "dismiss"):
            from recommender.hybrid import replace_disliked_recommendation
            replace_disliked_recommendation(user, db, feedback.game_id)
            invalidate_discover_batches(user.id)
        from services.retrain_trigger import record_feedback
        _fire_retrain_if_signal_threshold_crossed(record_feedback(settings.redis_url))
        return existing

    # Create new feedback
    # Get current model version from active RankingConfig
    from models import RankingConfig
    active_config = db.query(RankingConfig).filter(RankingConfig.is_active == True).first()
    model_version = active_config.version if active_config else None

    new_feedback = RecommendationFeedback(
        user_id=user.id,
        game_id=feedback.game_id,
        recommendation_id=feedback.recommendation_id,
        feedback_type=feedback.feedback_type,
        model_version=model_version,
        rank_position=feedback.rank_position,
    )
    db.add(new_feedback)
    db.commit()
    db.refresh(new_feedback)

    logger.info(f"Created feedback for user {steam_id} on game {feedback.game_id}: {feedback.feedback_type}")
    if feedback.feedback_type in ("dislike", "dismiss"):
        from recommender.hybrid import replace_disliked_recommendation
        replace_disliked_recommendation(user, db, feedback.game_id)
        invalidate_discover_batches(user.id)
    from services.retrain_trigger import record_feedback
    _fire_retrain_if_signal_threshold_crossed(record_feedback(settings.redis_url))
    return new_feedback


@router.delete("/feedback/{game_id}", status_code=204)
def remove_feedback(
    game_id: int,
    db: Session = Depends(get_db),
    steam_id: str = Depends(current_steam_id),
):
    """
    Remove (soft delete) the like/dislike feedback for a game.
    Sets removed_at timestamp instead of hard deleting.

    Scoped to like/dislike only — the only feedback types this endpoint is
    ever called for (see useRecommendationActions.ts, GameCard.tsx,
    FeedbackHistoryTab.tsx). Now that a game can carry both a like/dislike
    row AND a separate dismiss row (0049), an unscoped lookup here would
    be ambiguous about which one to remove.
    """
    user = get_or_create_user_for_session(db, steam_id)

    feedback = db.query(RecommendationFeedback).filter(
        RecommendationFeedback.user_id == user.id,
        RecommendationFeedback.game_id == game_id,
        RecommendationFeedback.feedback_type.in_(["like", "dislike"]),
        RecommendationFeedback.removed_at == None
    ).first()
    
    if not feedback:
        raise HTTPException(status_code=404, detail="Feedback not found")
    
    feedback.removed_at = datetime.now(timezone.utc)
    db.commit()

    # Removing a dislike can bring a previously-excluded game back into the
    # Discover/New-Releases candidate pool — don't leave it excluded for up
    # to 30 more minutes just because the cache doesn't know yet.
    if feedback.feedback_type == "dislike":
        invalidate_discover_batches(user.id)

    logger.info(f"Removed feedback for user {steam_id} on game {game_id}")
    return None


@router.get("/feedback", response_model=list[RecommendationFeedbackRead])
def get_feedback_history(
    type: Optional[str] = None,
    # 'like' | 'dislike' | None (all)
    include_removed: bool = False,
    db: Session = Depends(get_db),
    steam_id: str = Depends(current_steam_id),
):
    """
    Get user's feedback history.
    Optionally filter by type and include/exclude removed feedback.
    """
    user = get_or_create_user_for_session(db, steam_id)
    
    query = db.query(RecommendationFeedback).options(
        joinedload(RecommendationFeedback.game)
    ).filter(RecommendationFeedback.user_id == user.id)
    
    if not include_removed:
        query = query.filter(RecommendationFeedback.removed_at == None)
    
    if type and type in ['like', 'dislike']:
        query = query.filter(RecommendationFeedback.feedback_type == type)
    
    feedbacks = query.order_by(RecommendationFeedback.created_at.desc()).all()
    return feedbacks


@router.get("/quality-stats", response_model=RecommendationQualityStats)
def get_quality_stats(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    The app's own recommendation health, in one place — see
    specs/enhanced-recommendations.md Phase 4 ("prove it with numbers").
    Reads three stores built up across that phase's PRs: RankerEvalRun
    (eval-gate history), Recommendation.comparison_strength (weak-
    comparison rate on the current batch), Recommendation.
    explanation_grounding_score (mean grounding across already-generated
    explanations).

    Every section is independently sparse-data-safe: this account (like
    most) has near-zero real feedback volume, so most sections will
    often report status="no_data" with a human note rather than a
    misleading 0.0 or empty chart.
    """
    from collections import Counter
    from models import RankerEvalRun

    user = get_or_create_user_for_session(db, steam_id)

    latest_run = (
        db.query(RankerEvalRun)
        .filter(RankerEvalRun.user_id == user.id)
        .order_by(RankerEvalRun.created_at.desc())
        .first()
    )
    if latest_run is None:
        ranker = RankerQualityStats(status="no_data", note="No ranker retrain has run yet for this account.")
    else:
        ranker = RankerQualityStats(
            status="evaluated",
            last_evaluated_at=latest_run.created_at,
            ndcg_at_10=latest_run.candidate_ndcg_10,
            mrr=latest_run.candidate_mrr,
            baseline_ndcg_at_10=latest_run.baseline_ndcg_10,
            previous_ndcg_at_10=latest_run.previous_ndcg_10,
            n_test=latest_run.n_test,
            note=(
                f"From the most recent retrain — outcome: {latest_run.outcome}."
                if latest_run.outcome != "accepted"
                else "From the most recently accepted model."
            ),
        )

    recs = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()

    if not recs:
        comparisons = ComparisonQualityStats(status="no_data", note="No recommendations generated yet.")
    else:
        strength_counts = Counter(r.comparison_strength for r in recs if r.comparison_strength is not None)
        total_classified = strength_counts["strong"] + strength_counts["weak"] + strength_counts["ungrounded"]
        comparisons = ComparisonQualityStats(
            status="evaluated" if total_classified else "no_data",
            batch_generated_at=recs[0].generated_at,
            total=total_classified,
            strong=strength_counts["strong"],
            weak=strength_counts["weak"],
            ungrounded=strength_counts["ungrounded"],
            weak_rate=round(strength_counts["weak"] / total_classified, 4) if total_classified else None,
            note=(
                f"Current batch of {len(recs)} recommendation(s)."
                if total_classified
                else "Current batch predates comparison-strength tracking."
            ),
        )

    scored = [r.explanation_grounding_score for r in recs if r.explanation_grounding_score is not None]
    if not scored:
        explanations = ExplanationQualityStats(
            status="no_data",
            note="No explanations generated yet — open \"why you'd like this\" on a recommendation to generate one.",
        )
    else:
        explanations = ExplanationQualityStats(
            status="evaluated",
            scored=len(scored),
            mean_grounding_score=round(sum(scored) / len(scored), 4),
            note=f"Across {len(scored)} generated explanation(s) in the current batch.",
        )

    return RecommendationQualityStats(ranker=ranker, comparisons=comparisons, explanations=explanations)


@router.get("/feedback/stats", response_model=FeedbackStatsRead)
def get_feedback_stats(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Aggregated stats from the user's like/dislike feedback history —
    genres, themes, developers. Backs Feedback History's "Likes &
    Dislikes" section.
    """
    user = get_or_create_user_for_session(db, steam_id)
    return compute_feedback_stats(user, db)


@router.get("/ratings/stats", response_model=RatingsSummaryRead)
def get_ratings_summary(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Aggregate counts for the user's personal ratings and written reviews
    — their own assessment of games they've played, separate from a
    like/dislike verdict on a recommendation. Backs Feedback History's
    "Ratings & Reviews" section, alongside GET /ratings below.
    """
    user = get_or_create_user_for_session(db, steam_id)
    return build_ratings_summary(user, db)


@router.get("/ratings", response_model=list[RatedReviewedGameEntry])
def get_ratings(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Every game the user has personally rated and/or reviewed, with cover
    details — the individual-game list backing Feedback History's
    "Ratings & Reviews" section.
    """
    user = get_or_create_user_for_session(db, steam_id)
    return list_rated_reviewed_games(user, db)


@router.get("/taste-profile", response_model=TasteProfileRead)
def get_taste_profile(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    The system's inferred understanding of this user's taste — play
    history and questionnaire answers — not explicit feedback, which
    lives on Feedback History's Likes & Dislikes / Ratings & Reviews
    sections instead.
    """
    user = get_or_create_user_for_session(db, steam_id)
    return build_taste_profile_summary(user, db)
