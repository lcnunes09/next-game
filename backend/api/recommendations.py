from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from database import get_db
from models import User, Recommendation
from schemas import RecommendationRead

router = APIRouter()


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
    return recs


@router.post("/{steam_id}/refresh")
def refresh_recommendations(steam_id: str, db: Session = Depends(get_db)):
    """Trigger async recommendation refresh via Celery."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    from tasks.sync_tasks import refresh_recommendations_task
    refresh_recommendations_task.delay(steam_id)
    return {"status": "queued", "steam_id": steam_id}


@router.get("/{steam_id}/{steam_appid}/explanation")
def get_explanation(steam_id: str, steam_appid: int, db: Session = Depends(get_db)):
    """Get (or generate) an LLM explanation for a recommendation."""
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

    if not rec.explanation_text:
        from llm.ollama_client import generate_explanation
        from models import UserGame, Game
        top_games = (
            db.query(Game)
            .join(UserGame)
            .filter(UserGame.user_id == user.id)
            .order_by(UserGame.playtime_minutes.desc())
            .limit(5)
            .all()
        )
        explanation = generate_explanation(
            recommended_game=rec.game,
            top_played_games=top_games,
        )
        rec.explanation_text = explanation
        db.commit()

    return {"explanation": rec.explanation_text, "steam_appid": steam_appid}
