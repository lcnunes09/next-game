"""
Hybrid recommender combining ALS (collaborative) and content-based scores.
ALS weight = 0.7, content weight = 0.3 (adjustable).
Falls back to pure content-based when ALS has < 5 data points.
"""
from sqlalchemy.orm import Session
from typing import Optional

from models import User, UserGame, Game, Recommendation
from recommender.als_model import recommend_als, train_als, save_als_model
from recommender.content_model import recommend_content, train_content_model, save_content_model
from datetime import datetime

ALS_WEIGHT = 0.7
CONTENT_WEIGHT = 0.3


def get_top_played_games(user: User, db: Session, min_playtime: int = 30) -> list[int]:
    """Return internal game IDs for games with meaningful playtime."""
    user_games = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.playtime_minutes >= min_playtime)
        .order_by(UserGame.playtime_minutes.desc())
        .limit(50)
        .all()
    )
    return [ug.game_id for ug in user_games]


def generate_recommendations(user: User, db: Session, n: int = 20) -> list[dict]:
    """Generate hybrid recommendations for a user."""
    owned_ids = {ug.game_id for ug in db.query(UserGame).filter(UserGame.user_id == user.id).all()}
    top_played_ids = get_top_played_games(user, db)

    use_als = len(top_played_ids) >= 5

    als_scores: dict[int, float] = {}
    content_scores: dict[int, float] = {}

    if use_als:
        als_results = recommend_als(user.id, n=n * 2, filter_already_owned_ids=owned_ids)
        als_scores = {gid: score for gid, score in als_results}

    if top_played_ids:
        content_results = recommend_content(top_played_ids, n=n * 2, exclude_ids=owned_ids)
        content_scores = {gid: score for gid, score in content_results}

    # Normalize scores to [0, 1]
    def normalize(scores: dict) -> dict:
        if not scores:
            return {}
        max_s = max(scores.values()) or 1.0
        return {k: v / max_s for k, v in scores.items()}

    als_norm = normalize(als_scores)
    content_norm = normalize(content_scores)

    all_game_ids = set(als_norm) | set(content_norm)

    hybrid: list[tuple[int, float, float, float]] = []
    for gid in all_game_ids:
        a = als_norm.get(gid, 0.0)
        c = content_norm.get(gid, 0.0)
        combined = (ALS_WEIGHT * a + CONTENT_WEIGHT * c) if use_als else c
        hybrid.append((gid, combined, a, c))

    hybrid.sort(key=lambda x: x[1], reverse=True)

    results = []
    for gid, score, als_score, content_score in hybrid[:n]:
        game = db.query(Game).filter(Game.id == gid).first()
        if game:
            results.append({
                "game_id": gid,
                "steam_appid": game.steam_appid,
                "name": game.name,
                "header_image": game.header_image,
                "score": round(score, 4),
                "als_score": round(als_score, 4),
                "content_score": round(content_score, 4),
            })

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
            generated_at=datetime.utcnow(),
        )
        db.add(r)
    db.commit()


def retrain_models(db: Session):
    """Retrain both ALS and content models from current DB state."""
    # Build training data for ALS
    from sqlalchemy import select
    rows = db.execute(
        select(UserGame.user_id, UserGame.game_id, UserGame.playtime_minutes)
        .where(UserGame.playtime_minutes > 0)
    ).fetchall()

    if rows:
        user_games_data = [
            {"user_internal_id": r.user_id, "game_internal_id": r.game_id, "playtime_minutes": r.playtime_minutes}
            for r in rows
        ]
        als_model, als_meta = train_als(user_games_data)
        save_als_model(als_model, als_meta)

    # Build training data for content model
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
