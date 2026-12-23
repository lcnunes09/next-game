from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

import logging

from config import get_settings
from database import get_db
from api.deps import current_user
from models import User
from schemas import ChatMessage, ChatResponse, LlmStatusRead, LlmWarmRead, MoodSearchRead
from llm.ollama_client import AiDisabled, ChatModelError, chat, model_status, warm_model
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


AI_OFF_DETAIL = "AI is turned off."
BUSY_DETAIL = "The AI assistant is busy right now — try again in a moment."
CHAT_UNREACHABLE_DETAIL = "The assistant can't be reached right now. Make sure it is running, then try again."
CHAT_TIMEOUT_DETAIL = "The assistant took too long to answer. Try again, or ask a shorter question."


def require_ai_enabled() -> None:
    """503 with a plain message when the owner turned the AI off
    (`next-game ai off`). 503 rather than 404: the feature exists, it is just
    unavailable right now, and the UI shows the message as is."""
    if not settings.ai_enabled:
        raise HTTPException(status_code=503, detail=AI_OFF_DETAIL)


def _acquire_ollama_or_503() -> None:
    require_ai_enabled()
    try:
        acquire(settings.redis_url, _OLLAMA_BUCKET, lane=Lane.INTERACTIVE, timeout=10)
    except RateLimitTimeout:
        raise HTTPException(status_code=503, detail=BUSY_DETAIL)


def _chat_error(status_code: int, code: str, message: str) -> HTTPException:
    """The chat page picks its wording from `code`, never from the message
    text: codes are ai_off, busy, unreachable and timeout."""
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


@router.post("/chat", response_model=ChatResponse)
def gaming_chat(body: ChatMessage, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        _acquire_ollama_or_503()
    except HTTPException as exc:
        raise _chat_error(exc.status_code, "ai_off" if exc.detail == AI_OFF_DETAIL else "busy", exc.detail)
    # The facts the answer may cite are computed here, from the user's own
    # rows, before the model sees the question — see services/chat_grounding.
    history = [turn.model_dump() for turn in (body.history or [])]
    grounding = build_grounding(user, db, body.message, body.context_game_ids, history=history)
    logger.info(
        "[llm] chat_grounding selectors=%s personal=%s history_turns=%d",
        grounding.selectors_fired, grounding.is_personal, len(history),
    )
    try:
        response = chat(body.message, grounding=grounding, history=history)
    except AiDisabled:
        raise _chat_error(503, "ai_off", AI_OFF_DETAIL)
    except ChatModelError as exc:
        # 504 when the model was too slow, 503 when it could not be reached:
        # the page shows different advice for each, and neither is stored as
        # a turn of the conversation.
        if exc.kind == "timeout":
            raise _chat_error(504, "timeout", CHAT_TIMEOUT_DETAIL)
        raise _chat_error(503, "unreachable", CHAT_UNREACHABLE_DETAIL)
    return ChatResponse(response=response)


@router.post("/mood", response_model=MoodSearchRead)
def mood_game_search(body: ChatMessage, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _acquire_ollama_or_503()
    return build_mood_search_results(user, db, body.message)


# ── On-demand model lifecycle (specs/model-lifecycle.md, Phase 2) ────────────
# Ollama unloads the chat model after OLLAMA_KEEP_ALIVE idle minutes. The UI
# calls /warm when the user opens chat or focuses mood search, so loading
# starts while they type. Neither route takes an Ollama rate-limit slot:
# /warm is a no-op when the model is already loaded and /status only reads.


@router.post("/warm", response_model=LlmWarmRead, status_code=202)
def warm_assistant(background_tasks: BackgroundTasks, user: User = Depends(current_user)):
    # 202 Accepted: the load can take up to a minute, and the caller must not
    # wait for it. The task runs after the response is sent.
    if not settings.ai_enabled:
        return LlmWarmRead(status="disabled")
    background_tasks.add_task(warm_model)
    return LlmWarmRead(status="warming")


@router.get("/status", response_model=LlmStatusRead)
def assistant_status(user: User = Depends(current_user)):
    return LlmStatusRead(**model_status())
