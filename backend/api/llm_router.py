from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from config import get_settings
from database import get_db
from api.deps import current_user
from models import User, UserGame, Game
from schemas import ChatMessage, ChatResponse, MoodSearchRead
from llm.ollama_client import chat
from services.mood_search import build_mood_search_results
from services.rate_limiter import acquire, Lane, RateLimitTimeout

router = APIRouter()
settings = get_settings()

#: Both routes below hit the same single local Ollama process — one shared
#: bucket protects that one resource, not a per-user quota (same shape as
#: every other host-facing bucket in rate_limiter.BUCKETS).
_OLLAMA_BUCKET = "ollama"


def _acquire_ollama_or_503() -> None:
    try:
        acquire(settings.redis_url, _OLLAMA_BUCKET, lane=Lane.INTERACTIVE, timeout=10)
    except RateLimitTimeout:
        raise HTTPException(status_code=503, detail="The AI assistant is busy right now — try again in a moment.")


@router.post("/chat", response_model=ChatResponse)
def gaming_chat(body: ChatMessage, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _acquire_ollama_or_503()
    context_games = None
    if user and body.context_game_ids:
        context_games = (
            db.query(Game)
            .filter(Game.id.in_(body.context_game_ids))
            .all()
        )
    elif user:
        context_games = (
            db.query(Game)
            .join(UserGame)
            .filter(UserGame.user_id == user.id)
            .order_by(UserGame.playtime_minutes.desc())
            .limit(10)
            .all()
        )
    response = chat(body.message, context_games)
    return ChatResponse(response=response)


@router.post("/mood", response_model=MoodSearchRead)
def mood_game_search(body: ChatMessage, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _acquire_ollama_or_503()
    return build_mood_search_results(user, db, body.message)
