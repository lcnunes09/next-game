"""
Hybrid recommender — recommends games from the user's own backlog/unplayed
library based on similarity to their most-played (enjoyed) games.
Also supports discover: recommend games outside the user's library (catalog pool).
"""
import logging
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, exists, func
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path

from config import get_settings
from models import User, UserGame, Game, Recommendation, RankingConfig, UserProfile, RecommendationFeedback, UserWishlist
from recommender.content_model import (
    load_content_model,
    recommend_content,
    similarity_scores_for_ids,
    train_content_model,
    save_content_model,
)
from recommender.als_model import train_als, save_als_model
from recommender.features import (
    calculate_implicit_score,
    blend_taste_signal,
    extract_user_genre_preferences,
    extract_user_theme_preferences,
    build_feature_vector,
)
from recommender.logistic_ranker import load_ranker_model, predict_scores
from recommender.diversity import mmr_rerank, calculate_diversity_badge_multifactor
from services.embeddings import embed_text
from services.game_embeddings import get_game_embedding, embed_game_metadata

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RankingWeights:
    """Versioned ranking weights for hybrid scoring."""
    content: float = 0.40
    learned: float = 0.50
    novelty: float = 0.10

MIN_PLAYTIME_SEED = 30        # minutes — games with at least this much are seeds
HIGH_RATING_THRESHOLD = 6     # personal_rating >= this means "liked it" even if not finished


def get_active_ranking_config(db: Session) -> RankingWeights:
    """
    Get the active ranking configuration from the database.
    If none exists, create and return the default config.
    
    Args:
        db: Database session
    
    Returns:
        RankingWeights with current active configuration
    """
    active_config = db.query(RankingConfig).filter(RankingConfig.is_active == True).first()
    
    if active_config:
        return RankingWeights(
            content=active_config.content_weight,
            learned=active_config.learned_weight,
            novelty=active_config.novelty_weight,
        )
    
    # Create default config if none exists
    default_config = RankingConfig(
        version="v1.0.0",
        content_weight=0.40,
        learned_weight=0.50,
        novelty_weight=0.10,
        is_active=True,
        created_by="system",
        notes="Default ranking weights for Phase 2 baseline",
    )
    db.add(default_config)
    db.commit()
    
    logger.info("Created default ranking config v1.0.0")
    
    return RankingWeights(
        content=default_config.content_weight,
        learned=default_config.learned_weight,
        novelty=default_config.novelty_weight,
    )


def build_user_profile_dict(user: User, db: Session) -> dict:
    """
    Build user profile dictionary for feature engineering.
    
    Args:
        user: User object
        db: Database session
    
    Returns:
        Dict with genre_prefs, theme_prefs, questionnaire_responses
    """
    user_profile_row = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    recency_emphasis = (
        user_profile_row.taste_recency_emphasis if user_profile_row else 0.0
    )

    # Played games only; hidden titles must not influence inferred taste (spec)
    played_games_rows = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes > 0,
            UserGame.hidden.is_(False),
        )
        .all()
    )
    
    played_games = []
    genre_playcounts = {}  # genre → count of games
    genre_playtimes = {}   # genre → total hours
    themes_played = set()  # all unique themes
    total_playtime = 0.0
    
    for ug in played_games_rows:
        if not ug.game:
            continue
        implicit_score = calculate_implicit_score(
            playtime_minutes=ug.playtime_minutes,
            is_favorite=ug.is_favorite,
            personal_rating=ug.personal_rating,
            status=ug.status,
            achievement_progress=ug.achievement_score or 0.0,
        )
        taste_weight = blend_taste_signal(
            implicit_score, ug.last_played, recency_emphasis
        )
        played_games.append({
            "genres": ug.game.genres or [],
            "themes": ug.game.themes or [],
            "implicit_score": taste_weight,
        })
        
        # Track genre exposure and playtime
        hours = ug.playtime_minutes / 60.0
        total_playtime += hours
        for genre in (ug.game.genres or []):
            genre_playcounts[genre] = genre_playcounts.get(genre, 0) + 1
            genre_playtimes[genre] = genre_playtimes.get(genre, 0.0) + hours
        
        # Track themes
        for theme in (ug.game.themes or []):
            themes_played.add(theme)
    
    # Extract preferences
    genre_prefs = extract_user_genre_preferences(played_games)
    theme_prefs = extract_user_theme_preferences(played_games)
    
    # Extract top genres as a list (sorted by weight, take top 10)
    top_genres = sorted(genre_prefs.items(), key=lambda x: x[1], reverse=True)[:10]
    top_genres_list = [genre for genre, _ in top_genres]
    
    # Extract top themes as a list (sorted by weight, take top 10)
    top_themes = sorted(theme_prefs.items(), key=lambda x: x[1], reverse=True)[:10]
    top_themes_list = [theme for theme, _ in top_themes]
    
    # Build and embed user taste profile for semantic similarity
    taste_text_parts = []
    if top_genres_list:
        taste_text_parts.append(" ".join(top_genres_list))
    if top_themes_list:
        taste_text_parts.append(" ".join(top_themes_list))
    
    taste_embedding = None
    if taste_text_parts:
        taste_text = " ".join(taste_text_parts)
        try:
            taste_embedding = embed_text(taste_text)
            logger.info(
                "User %s taste profile embedded: %d genres, %d themes → 384-dim vector",
                user.steam_id,
                len(top_genres_list),
                len(top_themes_list),
            )
        except Exception as e:
            logger.warning("Failed to embed user taste profile for %s: %s", user.steam_id, e)
    
    logger.info(
        "User %s top genres: %s, top themes: %s (from %d played games)",
        user.steam_id,
        top_genres_list[:5],  # First 5 only for brevity
        top_themes_list[:5],
        len(played_games),
    )
    
    questionnaire_responses = (
        user_profile_row.questionnaire_responses if user_profile_row else None
    )
    
    return {
        "genre_prefs": genre_prefs,
        "theme_prefs": theme_prefs,
        "top_genres": top_genres_list,
        "top_themes": top_themes_list,
        "taste_embedding": taste_embedding,  # NEW - for semantic similarity
        "questionnaire_responses": questionnaire_responses,
        # Multi-factor diversity data
        "genre_playcounts": genre_playcounts,
        "genre_playtimes": genre_playtimes,
        "themes_played": themes_played,
        "total_played_games": len(played_games),
        "total_playtime": total_playtime,
    }


def get_seed_game_ids(user: User, db: Session) -> list[int]:
    """
    Games that express the user's taste profile.
    Hidden games are excluded — they must not influence recommendations (spec).

    Includes:
      - Games with meaningful playtime (played and presumably enjoyed)
      - Games rated ≥ HIGH_RATING_THRESHOLD, even if paused/abandoned
        (e.g. "SCUM: abandoned but rated 7 ★" → still a taste signal)
    """
    played_rows = (
        db.query(UserGame)
        .filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes >= MIN_PLAYTIME_SEED,
            UserGame.hidden.is_(False),
        )
        .order_by(UserGame.playtime_minutes.desc())
        .limit(30)
        .all()
    )
    seed_ids = {ug.game_id for ug in played_rows}

    # Also pull in any highly-rated games not yet in the seed set
    rated_rows = (
        db.query(UserGame)
        .filter(
            UserGame.user_id == user.id,
            UserGame.personal_rating >= HIGH_RATING_THRESHOLD,
            UserGame.hidden.is_(False),
        )
        .all()
    )
    for ug in rated_rows:
        seed_ids.add(ug.game_id)

    if not seed_ids:
        # Last resort: any touched non-hidden game
        rows = db.query(UserGame).filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes > 0,
            UserGame.hidden.is_(False),
        ).all()
        seed_ids = {ug.game_id for ug in rows}

    return list(seed_ids)


def get_candidate_game_ids(user: User, db: Session, seed_ids: set[int]) -> set[int]:
    """
    Games to consider recommending — unplayed backlog + paused/abandoned,
    EXCEPT games already used as seeds (they're taste signals, not suggestions).
    """
    rows = (
        db.query(UserGame)
        .filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes == 0,
            UserGame.hidden.is_(False),
        )
        .all()
    )
    candidate_ids = {ug.game_id for ug in rows}

    # Paused/abandoned games CAN be re-surfaced as candidates,
    # but only if they're NOT already in the seed set
    paused = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.status.in_(["paused", "abandoned"]))
        .all()
    )
    for ug in paused:
        if ug.game_id not in seed_ids:
            candidate_ids.add(ug.game_id)

    return candidate_ids


def get_discover_candidate_game_ids(user: User, db: Session) -> set[int]:
    """
    Games to consider for discover: not in the user's library, IGDB-enriched,
    capped to catalog size (top by igdb_rating).
    Filters out DLC (category != 0), adult content (Erotic theme), games with insufficient
    metadata, games the user has dismissed, and games already on the discover wishlist.
    """
    settings = get_settings()

    # Get dismissed game IDs so we exclude them
    dismissed_ids = {
        row[0]
        for row in db.query(RecommendationFeedback.game_id)
        .filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.feedback_type == "dismiss",
            RecommendationFeedback.removed_at.is_(None),
        )
        .all()
    }

    wishlist_ids = {
        row[0]
        for row in db.query(UserWishlist.game_id).filter(UserWishlist.user_id == user.id).all()
    }

    # Get candidates (IGDB-enriched, not in library, not DLC, not dismissed)
    candidates = (
        db.query(Game)
        .filter(
            Game.igdb_enriched_at.isnot(None),
            ~exists().where(and_(UserGame.user_id == user.id, UserGame.game_id == Game.id)),
            # Filter out DLC: category 0 = main game, 1 = DLC, 2 = expansion, etc.
            # NULL category is allowed (not yet enriched with category data)
            (Game.category == 0) | (Game.category.is_(None)),
        )
        .order_by(Game.igdb_rating.desc().nullslast())
        .limit(settings.catalog_size)
        .all()
    )

    # Filter out games with no genres (insufficient metadata), erotic content, dismissed, or wishlisted
    return {
        g.id for g in candidates
        if g.genres and len(g.genres) > 0  # Has genres
        and not (g.themes and "Erotic" in g.themes)  # Not erotic
        and g.id not in dismissed_ids  # Not dismissed by user
        and g.id not in wishlist_ids  # Already pinned on wishlist — shown there only
    }


def generate_discover_recommendations(user: User, db: Session, n: int = 20) -> list[dict]:
    """
    Returns up to n discover recommendations (games not in the user's library),
    ranked by hybrid scoring (content + learned + novelty). Live only — not persisted.
    """
    seed_ids_list = get_seed_game_ids(user, db)
    if not seed_ids_list:
        logger.info("No played games for user %s — cannot generate discover recommendations", user.steam_id)
        return []
    seed_ids = set(seed_ids_list)

    candidate_ids = get_discover_candidate_game_ids(user, db)
    if not candidate_ids:
        logger.info("No discover candidates for user %s", user.steam_id)
        return []

    # Get ranking weights
    weights = get_active_ranking_config(db)

    content_results = recommend_content(
        seed_ids_list,
        n=n * 3,  # Get more candidates for reranking
        include_only_ids=candidate_ids,
    )

    used_igdb_fallback = False
    if not content_results:
        used_igdb_fallback = True
        logger.warning(
            "[recommender] ranker_fallback=igdb_rating context=discover steam_id=%s "
            "reason=content_model_missing_or_no_overlap seeds=%d candidates=%d",
            user.steam_id,
            len(seed_ids_list),
            len(candidate_ids),
        )
        fallback_games = (
            db.query(Game)
            .filter(Game.id.in_(candidate_ids))
            .order_by(Game.igdb_rating.desc().nullslast())
            .limit(n * 3)
            .all()
        )
        content_results = [(g.id, round((g.igdb_rating or 50) / 100, 4)) for g in fallback_games]
    
    # Build content score map
    content_scores = {gid: score for gid, score in content_results}
    
    # Try to load learned ranker model
    model_path = Path("models/logistic_ranker_v1.pkl")
    ranker_model, feature_names, ranker_metadata = load_ranker_model(str(model_path))
    using_learned_ranker = ranker_model is not None
    
    # Build user profile for feature engineering
    user_profile_dict = build_user_profile_dict(user, db)
    
    # Get candidate games with metadata
    candidate_games = (
        db.query(Game)
        .filter(Game.id.in_([gid for gid, _ in content_results]))
        .all()
    )
    
    # Build feature vectors and predict learned scores
    learned_scores = {}
    if using_learned_ranker:
        candidates_for_ranking = []
        for game in candidate_games:
            candidate_dict = {
                "genres": game.genres or [],
                "themes": game.themes or [],
                "game_modes": game.game_modes or [],
                "popularity_score": game.popularity_score or 0.0,
                "review_sentiment_score": game.review_sentiment_score or 0.0,
                "igdb_rating": game.igdb_rating or 0.0,
                "hltb_main": game.hltb_main or 0.0,
            }
            features = build_feature_vector(user_profile_dict, candidate_dict)
            candidates_for_ranking.append({
                "game_id": game.id,
                "features": features,
            })
        
        # Predict scores
        learned_results = predict_scores(ranker_model, feature_names, candidates_for_ranking)
        learned_scores = {r["game_id"]: r["learned_score"] for r in learned_results}
    
    # Combine scores using ranking weights
    final_scores = []
    for game in candidate_games:
        content_score = content_scores.get(game.id, 0.0)
        learned_score = learned_scores.get(game.id, content_score)  # Fallback to content
        novelty_score = 1.0 - (game.popularity_score or 0.5)  # Less popular = more novel
        
        # Weighted combination
        if using_learned_ranker:
            hybrid_score = (
                weights.content * content_score +
                weights.learned * learned_score +
                weights.novelty * novelty_score
            )
        else:
            # If no learned ranker, use content score only
            hybrid_score = content_score
        
        final_scores.append((game.id, hybrid_score, content_score, learned_score))
    
    # Sort by hybrid score
    final_scores.sort(key=lambda x: x[1], reverse=True)

    # Get user's exploration preference (λ parameter for MMR)
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    exploration_preference = user_profile.exploration_preference if user_profile else 0.5
    
    # Prepare candidates for MMR reranking
    mmr_candidates = []
    for gid, hybrid_score, content_score, learned_score in final_scores:
        game = db.query(Game).filter(Game.id == gid).first()
        if game:
            mmr_candidates.append({
                "game_id": gid,
                "steam_appid": game.steam_appid,
                "name": game.name,
                "header_image": game.header_image,
                "score": hybrid_score,
                "genres": game.genres or [],
                "themes": game.themes or [],
                "als_score": 0.0,
                "content_score": content_score,
                "learned_score": learned_score,
                "using_learned_ranker": using_learned_ranker,
            })
    
    # Apply MMR diversity reranking
    reranked = mmr_rerank(
        mmr_candidates,
        lambda_param=exploration_preference,
        top_k=n,
        genre_key="genres",
        score_key="score",
    )
    
    # Extract user's taste embedding for semantic diversity badges
    user_taste_embedding = user_profile_dict.get("taste_embedding")
    
    logger.info(
        "Generating semantic diversity badges (discover) for user %s: λ=%.2f, has_taste_embedding=%s",
        user.steam_id,
        exploration_preference,
        user_taste_embedding is not None,
    )
    
    # Build final results with semantic diversity badges
    results = []
    for idx, item in enumerate(reranked):
        game = db.query(Game).filter(Game.id == item["game_id"]).first()
        
        # Get or create game embedding
        candidate_embedding = get_game_embedding(game) if game else None
        if candidate_embedding is None and game:
            # Try to embed on-the-fly (don't save to avoid transaction issues during generation)
            candidate_embedding = embed_game_metadata(game)
        
        # Use multi-factor diversity scoring
        diversity_badge, diversity_score = calculate_diversity_badge_multifactor(
            candidate_embedding=candidate_embedding,
            user_taste_embedding=user_taste_embedding,
            candidate_genres=game.genres or [] if game else [],
            candidate_themes=game.themes or [] if game else [],
            user_genre_playcounts=user_profile_dict.get("genre_playcounts", {}),
            user_genre_playtimes=user_profile_dict.get("genre_playtimes", {}),
            user_themes_played=user_profile_dict.get("themes_played", set()),
            total_played_games=user_profile_dict.get("total_played_games", 0),
            total_playtime=user_profile_dict.get("total_playtime", 0.0),
        )
        
        if idx == 0:
            logger.info(
                "First discover recommendation: game='%s', badge='%s', score=%.3f",
                item["name"],
                diversity_badge,
                diversity_score if diversity_score is not None else 0.0,
            )
        
        results.append({
            "game_id": item["game_id"],
            "steam_appid": item["steam_appid"],
            "name": item["name"],
            "header_image": item["header_image"],
            "score": round(item["score"], 4),
            "als_score": 0.0,
            "content_score": round(item["content_score"], 4),
            "learned_score": round(item["learned_score"], 4),
            "using_learned_ranker": item["using_learned_ranker"],
            "diversity_badge": diversity_badge,
            "diversity_score": round(diversity_score, 4) if diversity_score is not None else None,
        })

    ranker = "igdb_rating_fallback" if used_igdb_fallback else "content_similarity"
    logger.info(
        "Generated %d discover recommendations for %s (ranker=%s, seeds=%d, candidates=%d, learned_ranker=%s, λ=%.2f)",
        len(results),
        user.steam_id,
        ranker,
        len(seed_ids_list),
        len(candidate_ids),
        using_learned_ranker,
        exploration_preference,
    )
    return results


def score_wishlist_discover_games(user: User, db: Session, game_ids: list[int]) -> list[dict]:
    """
    Discover-style scores and badges for fixed catalog game IDs (wishlist).
    Same dict shape as generate_discover_recommendations rows. Preserves game_ids order.
    """
    if not game_ids:
        return []
    seed_ids_list = get_seed_game_ids(user, db)
    if not seed_ids_list:
        return []

    games = db.query(Game).filter(Game.id.in_(game_ids)).all()
    games_by_id = {g.id: g for g in games}

    weights = get_active_ranking_config(db)

    vectorizer, _, _ = load_content_model()
    sim_dict = similarity_scores_for_ids(seed_ids_list, game_ids) if vectorizer is not None else {}

    content_scores: dict[int, float] = {}
    for gid in game_ids:
        g = games_by_id.get(gid)
        if not g:
            continue
        if vectorizer is not None and gid in sim_dict:
            content_scores[gid] = sim_dict[gid]
        else:
            content_scores[gid] = round((g.igdb_rating or 50) / 100, 4)

    model_path = Path("models/logistic_ranker_v1.pkl")
    ranker_model, feature_names, ranker_metadata = load_ranker_model(str(model_path))
    using_learned_ranker = ranker_model is not None
    user_profile_dict = build_user_profile_dict(user, db)

    candidate_games = [games_by_id[gid] for gid in game_ids if gid in games_by_id]
    learned_scores: dict[int, float] = {}
    if using_learned_ranker:
        candidates_for_ranking = []
        for game in candidate_games:
            candidate_dict = {
                "genres": game.genres or [],
                "themes": game.themes or [],
                "game_modes": game.game_modes or [],
                "popularity_score": game.popularity_score or 0.0,
                "review_sentiment_score": game.review_sentiment_score or 0.0,
                "igdb_rating": game.igdb_rating or 0.0,
                "hltb_main": game.hltb_main or 0.0,
            }
            features = build_feature_vector(user_profile_dict, candidate_dict)
            candidates_for_ranking.append({"game_id": game.id, "features": features})
        learned_results = predict_scores(ranker_model, feature_names, candidates_for_ranking)
        learned_scores = {r["game_id"]: r["learned_score"] for r in learned_results}

    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    user_taste_embedding = user_profile_dict.get("taste_embedding")

    results: list[dict] = []
    for gid in game_ids:
        game = games_by_id.get(gid)
        if not game:
            continue
        content_score = content_scores.get(gid, 0.0)
        learned_score = learned_scores.get(gid, content_score)
        novelty_score = 1.0 - (game.popularity_score or 0.5)
        if using_learned_ranker:
            hybrid_score = (
                weights.content * content_score
                + weights.learned * learned_score
                + weights.novelty * novelty_score
            )
        else:
            hybrid_score = content_score

        candidate_embedding = get_game_embedding(game) if game else None
        if candidate_embedding is None and game:
            candidate_embedding = embed_game_metadata(game)
        diversity_badge, diversity_score = calculate_diversity_badge_multifactor(
            candidate_embedding=candidate_embedding,
            user_taste_embedding=user_taste_embedding,
            candidate_genres=game.genres or [],
            candidate_themes=game.themes or [],
            user_genre_playcounts=user_profile_dict.get("genre_playcounts", {}),
            user_genre_playtimes=user_profile_dict.get("genre_playtimes", {}),
            user_themes_played=user_profile_dict.get("themes_played", set()),
            total_played_games=user_profile_dict.get("total_played_games", 0),
            total_playtime=user_profile_dict.get("total_playtime", 0.0),
        )
        results.append(
            {
                "game_id": game.id,
                "steam_appid": game.steam_appid,
                "name": game.name,
                "header_image": game.header_image,
                "score": round(hybrid_score, 4),
                "als_score": 0.0,
                "content_score": round(content_score, 4),
                "learned_score": round(learned_score, 4),
                "using_learned_ranker": using_learned_ranker,
                "diversity_badge": diversity_badge,
                "diversity_score": round(diversity_score, 4) if diversity_score is not None else None,
            }
        )

    return results


def generate_recommendations(user: User, db: Session, n: int = 20) -> list[dict]:
    """
    Returns up to n recommendations from the user's own backlog,
    ranked by hybrid scoring (content + learned + novelty).
    """
    seed_ids_list = get_seed_game_ids(user, db)
    if not seed_ids_list:
        logger.info("No played games for user %s — cannot generate recommendations", user.steam_id)
        return []
    seed_ids = set(seed_ids_list)

    candidate_ids = get_candidate_game_ids(user, db, seed_ids)
    if not candidate_ids:
        logger.info("No backlog games for user %s — nothing to recommend", user.steam_id)
        return []

    # Get ranking weights
    weights = get_active_ranking_config(db)
    
    # Content-based similarity (requires trained model + IGDB data)
    content_results = recommend_content(
        seed_ids_list,
        n=n * 3,  # Get more candidates for reranking
        include_only_ids=candidate_ids,
    )

    used_igdb_fallback = False
    if not content_results:
        used_igdb_fallback = True
        logger.warning(
            "[recommender] ranker_fallback=igdb_rating context=library steam_id=%s "
            "reason=content_model_missing_or_no_overlap seeds=%d candidates=%d",
            user.steam_id,
            len(seed_ids_list),
            len(candidate_ids),
        )
        fallback_games = (
            db.query(Game)
            .filter(Game.id.in_(candidate_ids))
            .order_by(Game.igdb_rating.desc().nullslast())
            .limit(n * 3)
            .all()
        )
        content_results = [(g.id, round((g.igdb_rating or 50) / 100, 4)) for g in fallback_games]
    
    # Build content score map
    content_scores = {gid: score for gid, score in content_results}
    
    # Try to load learned ranker model
    model_path = Path("models/logistic_ranker_v1.pkl")
    ranker_model, feature_names, ranker_metadata = load_ranker_model(str(model_path))
    using_learned_ranker = ranker_model is not None
    
    # Build user profile for feature engineering
    user_profile_dict = build_user_profile_dict(user, db)
    
    # Get candidate games with metadata
    candidate_games = (
        db.query(Game)
        .filter(Game.id.in_([gid for gid, _ in content_results]))
        .all()
    )
    
    # Build feature vectors and predict learned scores
    learned_scores = {}
    if using_learned_ranker:
        candidates_for_ranking = []
        for game in candidate_games:
            candidate_dict = {
                "genres": game.genres or [],
                "themes": game.themes or [],
                "game_modes": game.game_modes or [],
                "popularity_score": game.popularity_score or 0.0,
                "review_sentiment_score": game.review_sentiment_score or 0.0,
                "igdb_rating": game.igdb_rating or 0.0,
                "hltb_main": game.hltb_main or 0.0,
            }
            features = build_feature_vector(user_profile_dict, candidate_dict)
            candidates_for_ranking.append({
                "game_id": game.id,
                "features": features,
            })
        
        # Predict scores
        learned_results = predict_scores(ranker_model, feature_names, candidates_for_ranking)
        learned_scores = {r["game_id"]: r["learned_score"] for r in learned_results}
    
    # Combine scores using ranking weights
    final_scores = []
    for game in candidate_games:
        content_score = content_scores.get(game.id, 0.0)
        learned_score = learned_scores.get(game.id, content_score)  # Fallback to content
        novelty_score = 1.0 - (game.popularity_score or 0.5)  # Less popular = more novel
        
        # Weighted combination
        if using_learned_ranker:
            hybrid_score = (
                weights.content * content_score +
                weights.learned * learned_score +
                weights.novelty * novelty_score
            )
        else:
            # If no learned ranker, use content score only
            hybrid_score = content_score
        
        final_scores.append((game.id, hybrid_score, content_score, learned_score))
    
    # Sort by hybrid score
    final_scores.sort(key=lambda x: x[1], reverse=True)
    
    # Get user's exploration preference (λ parameter for MMR)
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    exploration_preference = user_profile.exploration_preference if user_profile else 0.5
    
    # Prepare candidates for MMR reranking
    mmr_candidates = []
    for gid, hybrid_score, content_score, learned_score in final_scores:
        game = db.query(Game).filter(Game.id == gid).first()
        if game:
            mmr_candidates.append({
                "game_id": gid,
                "steam_appid": game.steam_appid,
                "name": game.name,
                "header_image": game.header_image,
                "score": hybrid_score,
                "genres": game.genres or [],
                "themes": game.themes or [],
                "als_score": 0.0,
                "content_score": content_score,
                "learned_score": learned_score,
                "using_learned_ranker": using_learned_ranker,
            })
    
    # Apply MMR diversity reranking
    # λ = exploration_preference (0.0 = pure diversity, 1.0 = pure relevance)
    reranked = mmr_rerank(
        mmr_candidates,
        lambda_param=exploration_preference,
        top_k=n,
        genre_key="genres",
        score_key="score",
    )
    
    # Extract user's taste embedding for semantic diversity badges
    user_taste_embedding = user_profile_dict.get("taste_embedding")
    
    logger.info(
        "Generating semantic diversity badges for user %s: λ=%.2f, has_taste_embedding=%s",
        user.steam_id,
        exploration_preference,
        user_taste_embedding is not None,
    )
    
    # Build final results with semantic diversity badges
    results = []
    for idx, item in enumerate(reranked):
        game = db.query(Game).filter(Game.id == item["game_id"]).first()
        
        # Get or create game embedding
        candidate_embedding = get_game_embedding(game) if game else None
        if candidate_embedding is None and game:
            # Try to embed on-the-fly (don't save to avoid transaction issues during generation)
            candidate_embedding = embed_game_metadata(game)
        
        # Use multi-factor diversity scoring
        diversity_badge, diversity_score = calculate_diversity_badge_multifactor(
            candidate_embedding=candidate_embedding,
            user_taste_embedding=user_taste_embedding,
            candidate_genres=game.genres or [] if game else [],
            candidate_themes=game.themes or [] if game else [],
            user_genre_playcounts=user_profile_dict.get("genre_playcounts", {}),
            user_genre_playtimes=user_profile_dict.get("genre_playtimes", {}),
            user_themes_played=user_profile_dict.get("themes_played", set()),
            total_played_games=user_profile_dict.get("total_played_games", 0),
            total_playtime=user_profile_dict.get("total_playtime", 0.0),
        )
        
        if idx == 0:
            logger.info(
                "First recommendation: game='%s', badge='%s', score=%.3f",
                item["name"],
                diversity_badge,
                diversity_score if diversity_score is not None else 0.0,
            )
        
        results.append({
            "game_id": item["game_id"],
            "steam_appid": item["steam_appid"],
            "name": item["name"],
            "header_image": item["header_image"],
            "score": round(item["score"], 4),
            "als_score": 0.0,
            "content_score": round(item["content_score"], 4),
            "learned_score": round(item["learned_score"], 4),
            "using_learned_ranker": item["using_learned_ranker"],
            "diversity_badge": diversity_badge,
            "diversity_score": round(diversity_score, 4) if diversity_score is not None else None,
        })

    ranker = "igdb_rating_fallback" if used_igdb_fallback else "content_similarity"
    logger.info(
        "Generated %d recommendations for %s (ranker=%s, seeds=%d, candidates=%d, learned_ranker=%s, λ=%.2f)",
        len(results),
        user.steam_id,
        ranker,
        len(seed_ids_list),
        len(candidate_ids),
        using_learned_ranker,
        exploration_preference,
    )
    return results


def save_recommendations(user: User, db: Session, recs: list[dict]):
    """Persist recommendations to DB, replacing previous ones."""
    db.query(Recommendation).filter(Recommendation.user_id == user.id).delete()
    for rec in recs:
        game = db.query(Game).filter(Game.steam_appid == rec["steam_appid"]).first()
        r = Recommendation(
            user_id=user.id,
            game_id=game.id if game else None,
            steam_appid=rec["steam_appid"],
            name=rec["name"],
            header_image=rec["header_image"],
            score=rec["score"],
            als_score=rec["als_score"],
            content_score=rec["content_score"],
            learned_score=rec.get("learned_score"),
            using_learned_ranker=rec.get("using_learned_ranker", False),
            diversity_badge=rec.get("diversity_badge"),
            diversity_score=rec.get("diversity_score"),
            generated_at=datetime.now(timezone.utc),
        )
        db.add(r)
    db.commit()


def retrain_models(db: Session):
    """Retrain content model, learned ranker, and ALS (if enough data) from current DB state."""
    from sqlalchemy import select
    from recommender.logistic_ranker import train_logistic_ranker, save_ranker_model
    from pathlib import Path

    # Content model — uses IGDB-enriched games
    games = db.query(Game).filter(Game.igdb_enriched_at.isnot(None)).all()
    if games:
        games_data = [
            {
                "id": g.id,
                "steam_appid": g.steam_appid,
                "genres": g.genres or [],
                "themes": g.themes or [],
                "game_modes": g.game_modes or [],
                "developer": g.developer,
            }
            for g in games
        ]
        vectorizer, tfidf_matrix, meta = train_content_model(games_data)
        save_content_model(vectorizer, tfidf_matrix, meta)
        logger.info("Content model trained on %d games", len(games))
    else:
        logger.warning("No IGDB-enriched games — content model not trained")
    
    # Learned ranker — train for each user with sufficient data
    users = db.query(User).all()
    for user in users:
        try:
            # Build user profile
            played_games_data = []
            user_games = db.query(UserGame).filter(UserGame.user_id == user.id).all()
            
            for ug in user_games:
                if ug.playtime_minutes < 30:
                    continue
                game = ug.game
                if not game:
                    continue
                played_games_data.append({
                    "genres": game.genres or [],
                    "themes": game.themes or [],
                    "playtime_minutes": ug.playtime_minutes,
                })
            
            genre_prefs = extract_user_genre_preferences(played_games_data)
            theme_prefs = extract_user_theme_preferences(played_games_data)
            
            # Get feedback data (Phase 0A-v2)
            from models import RecommendationFeedback
            from recommender.features import extract_feedback_genre_preferences
            
            feedbacks = db.query(RecommendationFeedback).options(
                joinedload(RecommendationFeedback.game)
            ).filter(
                RecommendationFeedback.user_id == user.id,
                RecommendationFeedback.removed_at == None
            ).all()
            
            feedback_games_data = []
            liked_developers = set()
            disliked_developers = set()
            
            for fb in feedbacks:
                if fb.game:
                    feedback_games_data.append({
                        "genres": fb.game.genres or [],
                        "feedback_type": fb.feedback_type,
                    })
                    if fb.feedback_type == "like" and fb.game.developer:
                        liked_developers.add(fb.game.developer)
                    elif fb.feedback_type == "dislike" and fb.game.developer:
                        disliked_developers.add(fb.game.developer)
            
            feedback_genre_prefs = extract_feedback_genre_preferences(feedback_games_data)
            
            user_profile_dict = {
                "genre_prefs": genre_prefs,
                "theme_prefs": theme_prefs,
                "questionnaire_responses": None,
                "feedback_genre_prefs": feedback_genre_prefs,
                "liked_developers": liked_developers,
                "disliked_developers": disliked_developers,
            }
            
            # Build training examples
            training_examples = []
            
            # Create feedback lookup for quick access
            feedback_lookup = {fb.game_id: fb.feedback_type for fb in feedbacks}
            
            for ug in user_games:
                game = ug.game
                if not game:
                    continue
                
                # Skip games with no meaningful signal
                if ug.playtime_minutes == 0 and game.id not in feedback_lookup:
                    continue
                
                candidate_dict = {
                    "genres": game.genres or [],
                    "themes": game.themes or [],
                    "game_modes": game.game_modes or [],
                    "developer": game.developer,
                    "popularity_score": game.popularity_score or 0.0,
                    "review_sentiment_score": game.review_sentiment_score or 0.0,
                    "igdb_rating": game.igdb_rating or 0.0,
                    "hltb_main": game.hltb_main or 0.0,
                }
                
                features = build_feature_vector(user_profile_dict, candidate_dict)
                
                # Labeling strategy (Phase 0A-v2: includes explicit feedback):
                # Positive (1): 
                #   - Explicit like feedback
                #   - Games with significant playtime (≥60 min)
                #   - Marked as played/playing/favorite
                #   - High rating (≥8)
                # Negative (0):
                #   - Explicit dislike feedback
                #   - Minimal playtime (<60 min) and not favorite
                #   - Abandoned/paused status
                #   - Low rating (≤4)
                
                feedback_type = feedback_lookup.get(game.id)
                
                if feedback_type == "like":
                    label = 1
                elif feedback_type == "dislike":
                    label = 0
                elif ug.personal_rating and ug.personal_rating >= 8:
                    label = 1
                elif ug.personal_rating and ug.personal_rating <= 4:
                    label = 0
                elif ug.playtime_minutes >= 60 or ug.status in ('played', 'playing') or ug.is_favorite:
                    label = 1
                elif ug.status in ('abandoned', 'paused'):
                    label = 0
                elif ug.playtime_minutes < 60:
                    label = 0
                else:
                    continue  # Skip ambiguous cases
                
                training_examples.append({"features": features, "label": label})
            
            if len(training_examples) >= 4:
                model, feature_names, metrics = train_logistic_ranker(training_examples)
                if model:
                    # Use generic model name for single-user app
                    model_path = Path("models") / "logistic_ranker_v1.pkl"
                    save_ranker_model(model, feature_names, metrics, str(model_path))
                    logger.info("Learned ranker trained for user %s: %d examples, %s", 
                               user.steam_id, len(training_examples), metrics)
                else:
                    logger.warning("Learned ranker training failed for user %s", user.steam_id)
            else:
                logger.info("Not enough training data for user %s (%d examples)", 
                           user.steam_id, len(training_examples))
        except Exception as e:
            logger.error("Error training ranker for user %s: %s", user.steam_id, e)
            import traceback
            traceback.print_exc()

    # ALS model — only useful when there are multiple users or rich data
    rows = db.execute(
        select(UserGame.user_id, UserGame.game_id, UserGame.playtime_minutes)
        .where(UserGame.playtime_minutes > 0)
    ).fetchall()

    if len(rows) >= 5:
        try:
            user_games_data = [
                {"user_internal_id": r.user_id, "game_internal_id": r.game_id, "playtime_minutes": r.playtime_minutes}
                for r in rows
            ]
            als_model, als_meta, als_matrix = train_als(user_games_data)
            save_als_model(als_model, als_meta, als_matrix)
            logger.info("ALS model trained on %d interactions", len(rows))
        except Exception:
            logger.warning("ALS training failed (non-fatal — content model is primary)")
