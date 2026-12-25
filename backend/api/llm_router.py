from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

import asyncio
import logging
import threading
import time
from typing import Callable, Optional, TypeVar

from config import get_settings
from database import get_db
from api.deps import current_user
from models import ChatGlossaryEntry, User
from schemas import ChatChip, ChatLearningIn, ChatLearningRead, GlossaryEntryIn, GlossaryEntryRead, GlossaryRead, ChatFeedbackIn, ChatGameRef, ChatMessage, ChatResponse, LlmStatusRead, LlmWarmRead, MoodSearchRead
from llm.chat_call import ChatCall
from llm.chat_guard import BLANK_MESSAGE_REPLY, INSTRUCTIONS_REPLY, asks_for_instructions, has_no_question
from llm.ollama_client import AiDisabled, ChatCancelled, ChatModelError, ChatReport, chat, model_status, warm_model
from services import chat_glossary, chat_learning
from services.chat_grounding import build_grounding, games_named_in, load_library_snapshot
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
CHAT_TIMEOUT_DETAIL = "The assistant took too long to answer. It may still have been loading, so trying again is usually faster."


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


T = TypeVar("T")

#: How often a running chat request checks that the browser is still there.
DISCONNECT_POLL_SECONDS = 0.5


async def run_cancellable(request, work: Callable[[ChatCall], T], poll_seconds: float = DISCONNECT_POLL_SECONDS) -> Optional[T]:
    """Run blocking `work` in a thread and cancel its model call if the
    browser goes away (Stop, a closed tab, a page timeout). Returns None
    when it was cancelled. Without this the model would keep generating for
    an answer nobody will read, and the next question would wait behind it."""
    call = ChatCall()
    task = asyncio.ensure_future(asyncio.to_thread(work, call))
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=poll_seconds)
            if not task.done() and await request.is_disconnected():
                call.cancel()
                break
        return await task
    except ChatCancelled:
        return None


MAX_CHAT_CARDS = 5


def _game_cards(user: User, db: Session, text: str) -> list[ChatGameRef]:
    """The library games `text` names, as data for the cards under the answer.
    Built from the answer the player sees, so a game in a removed sentence has
    no card."""
    rows = load_library_snapshot(user, db)
    return [
        ChatGameRef(
            game_id=ug.game_id, name=ug.game.name, status=ug.status, hours=round((ug.playtime_minutes or 0) / 60, 1),
            steam_appid=ug.game.steam_appid, header_image=ug.game.header_image, igdb_cover_url=ug.game.igdb_cover_url,
        )
        for ug in games_named_in(text, rows, cap=MAX_CHAT_CARDS)
    ]


@router.post("/chat", response_model=ChatResponse)
async def gaming_chat(request: Request, body: ChatMessage, db: Session = Depends(get_db), user: User = Depends(current_user)):
    report = ChatReport()
    seen: dict = {"selectors": "", "unrecognised": None, "chips": ()}

    def answer(call: ChatCall) -> str:
        # Nothing to answer, or a request for the assistant's own instructions:
        # a fixed reply, no library read and no model call.
        if has_no_question(body.message):
            report.source = "notice"
            return BLANK_MESSAGE_REPLY
        if asks_for_instructions(body.message):
            report.source = "notice"
            return INSTRUCTIONS_REPLY
        try:
            require_ai_enabled()
        except HTTPException as exc:
            raise _chat_error(exc.status_code, "ai_off", exc.detail)
        # The facts the answer may cite are computed here, from the user's own
        # rows, before the model sees the question — see services/chat_grounding.
        history = [turn.model_dump() for turn in (body.history or [])]
        grounding = build_grounding(user, db, body.message, body.context_game_ids, history=history,
                                    thread_id=body.thread_id)
        seen["selectors"] = ",".join(map(str, grounding.selectors_fired))
        seen["unrecognised"] = grounding.unrecognised
        seen["chips"] = grounding.chips
        logger.info(
            "[llm] chat_grounding selectors=%s personal=%s history_turns=%d",
            grounding.selectors_fired, grounding.is_personal, len(history),
        )
        if grounding.aggregate_answer is not None:
            # One plain count or total: the sentence is computed from the rows,
            # so there is nothing for a model to add and no slot to wait for.
            report.source = "direct"
            return grounding.aggregate_answer
        try:
            _acquire_ollama_or_503()
        except HTTPException as exc:
            raise _chat_error(exc.status_code, "ai_off" if exc.detail == AI_OFF_DETAIL else "busy", exc.detail)
        try:
            text = chat(grounding.effective_message or body.message, grounding=grounding, history=history, call=call, report=report)
            # What was assumed is fixed text, added after the model's answer was checked.
            return f"{text}\n\n{grounding.answer_note}" if grounding.answer_note else text
        except AiDisabled:
            raise _chat_error(503, "ai_off", AI_OFF_DETAIL)
        except ChatModelError as exc:
            # 504 when the model was too slow, 503 when it could not be reached:
            # the page shows different advice for each, and neither is stored as
            # a turn of the conversation.
            if exc.kind == "timeout":
                # A timeout usually means the model was still loading, and
                # Ollama drops that load with the request. Start it again so
                # the retry finds a warm model.
                threading.Thread(target=warm_model, daemon=True).start()
                raise _chat_error(504, "timeout", CHAT_TIMEOUT_DETAIL)
            raise _chat_error(503, "unreachable", CHAT_UNREACHABLE_DETAIL)

    started = time.monotonic()
    response = await run_cancellable(request, answer)
    if response is None:
        return Response(status_code=499)  # the browser is gone; nobody reads this
    turn = None
    if not has_no_question(body.message):
        # Kept on this machine only, and only while the player's switch is on.
        turn = chat_learning.record_turn(
            db, user, thread_id=body.thread_id, question=body.message, answer=response, source=report.source,
            dropped_sentences=report.dropped_sentences, selectors=seen["selectors"],
            model_ms=int((time.monotonic() - started) * 1000),
        )
    return ChatResponse(
        response=response, source=report.source, dropped_sentences=report.dropped_sentences,
        games=_game_cards(user, db, response), turn_id=turn.id if turn else None,
        suggest_word=_suggestion(db, user, seen["unrecognised"]),
        chips=[ChatChip(label=c.label, message=c.message) for c in seen["chips"]],
    )


def _suggestion(db: Session, user: User, word: Optional[str]) -> Optional[str]:
    """The unrecognised word, when the player may teach it: learning is on and
    it is not already in their glossary."""
    if not word or not chat_glossary.is_savable(word) or not chat_learning.is_on(user) or chat_glossary.is_known_phrase(db, user, word):
        return None
    return word


@router.get("/chat/learning", response_model=ChatLearningRead)
def learning_state(db: Session = Depends(get_db), user: User = Depends(current_user)):
    # status() also removes entries past the retention period, as every read of
    # the saved data does, so this GET is not strictly read-only.
    return chat_learning.status(db, user)


@router.put("/chat/learning", response_model=ChatLearningRead)
def learning_switch(body: ChatLearningIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Turn keeping chat turns on or off. Turning it off keeps what is already
    saved; removing it is `next-game data chat delete`, run on this computer."""
    chat_learning.set_enabled(db, user, body.enabled)
    return chat_learning.status(db, user)


@router.get("/chat/glossary", response_model=GlossaryRead)
def glossary_list(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return {"enabled": chat_learning.is_on(user), "entries": chat_glossary.list_entries(db, user),
            "options": chat_glossary.options(db, user)}


@router.post("/chat/glossary", response_model=GlossaryEntryRead, status_code=201)
def glossary_add(body: GlossaryEntryIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        entry = chat_glossary.add_entry(db, user, body.phrase, body.kind, body.target, game_id=body.game_id)
    except chat_glossary.GlossaryRefused as err:
        raise HTTPException(status_code=409, detail=chat_glossary.refusal_code_message(err))
    return next(e for e in chat_glossary.list_entries(db, user) if e["id"] == entry.id)


@router.delete("/chat/glossary/{entry_id}", status_code=204)
def glossary_delete(entry_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(ChatGlossaryEntry).filter_by(id=entry_id, user_id=user.id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="That entry was not found.")
    db.delete(row)
    db.commit()
    return Response(status_code=204)


@router.post("/chat/feedback", status_code=204)
def chat_feedback(body: ChatFeedbackIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """A thumbs up or down, or a "this is wrong" note, on one saved turn. The
    note is stored for review only; it never changes an answer."""
    try:
        chat_learning.record_feedback(
            db, user, body.turn_id, rating=body.rating, correction=body.correction, game_id=body.correction_game_id,
        )
    except chat_learning.TurnNotFound:
        raise HTTPException(status_code=404, detail="That answer was not found.")
    except chat_learning.LearningOff:
        raise HTTPException(status_code=409, detail="Learning is turned off, so nothing was saved.")
    return Response(status_code=204)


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
