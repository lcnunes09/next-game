from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

import logging

from config import get_settings
from database import get_db
from api.deps import current_user
from models import User
from schemas import ChatMessage, ChatResponse, MoodSearchRead
from llm.ollama_client import chat
from services.chat_grounding import build_grounding
from services.mood_search import build_mood_search_results
from services.rate_limiter import acquire, Lane, RateLimitTimeout

logger = logging.getLogger(__name__)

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
    # The facts the answer may cite are computed here, from the user's own
    # rows, before the model sees the question — see services/chat_grounding.
    history = [turn.model_dump() for turn in (body.history or [])]
    grounding = build_grounding(user, db, body.message, body.context_game_ids, history=history)
    logger.info(
        "[llm] chat_grounding selectors=%s personal=%s history_turns=%d",
        grounding.selectors_fired, grounding.is_personal, len(history),
    )
    response = chat(body.message, grounding=grounding, history=history)
    return ChatResponse(response=response)


@router.post("/mood", response_model=MoodSearchRead)
def mood_game_search(body: ChatMessage, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _acquire_ollama_or_503()
    return build_mood_search_results(user, db, body.message)
