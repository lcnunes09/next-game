"""
Hybrid recommender — recommends games from the user's own backlog/unplayed
library based on similarity to their most-played (enjoyed) games.
Also supports discover: recommend games outside the user's library (catalog pool).
"""
import logging
from sqlalchemy.orm import Session
from sqlalchemy import and_, exists, func
from datetime import datetime, timezone
from dataclasses import dataclass

from config import get_settings
from models import User, UserGame, Game, Recommendation, RankingConfig
from recommender.content_model import recommend_content, train_content_model, save_content_model
from recommender.als_model import train_als, save_als_model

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


def get_seed_game_ids(user: User, db: Session) -> list[int]:
    """
    Games that express the user's taste profile.
    Includes:
      - Games with meaningful playtime (played and presumably enjoyed)
      - Games rated ≥ HIGH_RATING_THRESHOLD, even if paused/abandoned
        (e.g. "SCUM: abandoned but rated 7 ★" → still a taste signal)
    """
    played_rows = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.playtime_minutes >= MIN_PLAYTIME_SEED)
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
        )
        .all()
    )
    for ug in rated_rows:
        seed_ids.add(ug.game_id)

    if not seed_ids:
        # Last resort: any touched game
        rows = db.query(UserGame).filter(
            UserGame.user_id == user.id, UserGame.playtime_minutes > 0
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
    Filters out DLC (category != 0), adult content (Erotic theme), and games with insufficient metadata.
    """
    settings = get_settings()
    
    # Get all candidates first
    # Get candidates (IGDB-enriched, not in library, not DLC)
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
    
    # Filter out games with no genres (insufficient metadata) or erotic content in Python
    # This avoids using array operators that don't work in SQLite tests
    return {
        g.id for g in candidates 
        if g.genres and len(g.genres) > 0  # Has genres
        and not (g.themes and "Erotic" in g.themes)  # Not erotic
    }


def generate_discover_recommendations(user: User, db: Session, n: int = 20) -> list[dict]:
    """
    Returns up to n discover recommendations (games not in the user's library),
    ranked by content similarity to the user's seeds. Live only — not persisted.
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

    content_results = recommend_content(
        seed_ids_list,
        n=n,
        include_only_ids=candidate_ids,
    )

    if not content_results:
        logger.info("Content model unavailable for %s discover — falling back to IGDB rating", user.steam_id)
        fallback_games = (
            db.query(Game)
            .filter(Game.id.in_(candidate_ids))
            .order_by(Game.igdb_rating.desc().nullslast())
            .limit(n)
            .all()
        )
        content_results = [(g.id, round((g.igdb_rating or 50) / 100, 4)) for g in fallback_games]

    results = []
    for gid, score in content_results[:n]:
        game = db.query(Game).filter(Game.id == gid).first()
        if game:
            results.append({
                "game_id": gid,
                "steam_appid": game.steam_appid,
                "name": game.name,
                "header_image": game.header_image,
                "score": round(score, 4),
                "als_score": 0.0,
                "content_score": round(score, 4),
            })

    logger.info(
        "Generated %d discover recommendations for %s (seeds: %d, candidates: %d)",
        len(results), user.steam_id, len(seed_ids_list), len(candidate_ids),
    )
    return results


def generate_recommendations(user: User, db: Session, n: int = 20) -> list[dict]:
    """
    Returns up to n recommendations from the user's own backlog,
    ranked by content similarity to their most-played games.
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

    # Content-based similarity (requires trained model + IGDB data)
    content_results = recommend_content(
        seed_ids_list,
        n=n,
        include_only_ids=candidate_ids,
    )

    # Fallback: IGDB rating order when content model isn't ready
    if not content_results:
        logger.info("Content model unavailable for %s — falling back to IGDB rating", user.steam_id)
        fallback_games = (
            db.query(Game)
            .filter(Game.id.in_(candidate_ids))
            .order_by(Game.igdb_rating.desc().nullslast())
            .limit(n)
            .all()
        )
        content_results = [(g.id, round((g.igdb_rating or 50) / 100, 4)) for g in fallback_games]

    results = []
    for gid, score in content_results[:n]:
        game = db.query(Game).filter(Game.id == gid).first()
        if game:
            results.append({
                "game_id": gid,
                "steam_appid": game.steam_appid,
                "name": game.name,
                "header_image": game.header_image,
                "score": round(score, 4),
                "als_score": 0.0,
                "content_score": round(score, 4),
            })

    logger.info(
        "Generated %d recommendations for %s (seeds: %d, candidates: %d)",
        len(results), user.steam_id, len(seed_ids_list), len(candidate_ids),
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
            generated_at=datetime.now(timezone.utc),
        )
        db.add(r)
    db.commit()


def retrain_models(db: Session):
    """Retrain content model (and ALS if enough data) from current DB state."""
    from sqlalchemy import select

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
