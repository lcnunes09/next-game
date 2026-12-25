"""The local chat-learning store: the player's chat questions and answers, kept
on this machine only, with thumbs and "this is wrong" notes, so quality can be
measured and the golden set can grow (specs/chat-visible-grounding.md, L1).

Rules this module keeps: nothing is stored while the switch is off; everything
is removed with its thread, by `next-game data chat delete`, or after the
retention period; the export carries no user id, thread id or path; nothing
here is ever read back into an answer, so a stored note can never override a
fact the app computed.
"""
from __future__ import annotations

import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from models import ChatFeedback, ChatGlossaryEntry, ChatTurn, Game, RecommendationDelivered, User

DEFAULT_RETENTION_MONTHS = 12
MAX_RETENTION_MONTHS = 120


def parse_retention(raw: Optional[str]) -> int:
    """Months to keep a turn, from CHAT_LEARNING_RETENTION_MONTHS. Anything that
    is not a whole number from 1 to 120 gives the default, so a typo can never
    keep data forever or delete it all at once."""
    try:
        months = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_RETENTION_MONTHS
    return months if 1 <= months <= MAX_RETENTION_MONTHS else DEFAULT_RETENTION_MONTHS


#: Months a turn is kept. Change it with CHAT_LEARNING_RETENTION_MONTHS.
RETENTION_MONTHS = parse_retention(os.environ.get("CHAT_LEARNING_RETENTION_MONTHS"))
MAX_CORRECTION_CHARS = 500
MAX_TEXT_CHARS = 4000


class TurnNotFound(LookupError):
    """The turn does not exist or is not this user's."""


class LearningOff(RuntimeError):
    """The player turned learning off, so nothing new is kept."""


def is_on(user: User) -> bool:
    return bool(user.chat_learning)


def set_enabled(db: Session, user: User, enabled: bool) -> None:
    user.chat_learning = bool(enabled)
    db.commit()


def record_turn(db: Session, user: User, *, thread_id: Optional[str], question: str, answer: str, source: str,
                dropped_sentences: int, selectors: str, model_ms: int) -> Optional[ChatTurn]:
    """Store one turn, or nothing when learning is off. Old turns are pruned on
    the way, so retention needs no scheduler."""
    if not is_on(user):
        return None
    turn = ChatTurn(
        user_id=user.id, thread_id=(thread_id or None), question=question[:MAX_TEXT_CHARS],
        answer=answer[:MAX_TEXT_CHARS], source=source, dropped_sentences=dropped_sentences,
        selectors=selectors[:300], model_ms=max(0, int(model_ms)),
    )
    db.add(turn)
    db.commit()
    prune(db, RETENTION_MONTHS)
    return turn


def record_feedback(db: Session, user: User, turn_id: int, *, rating: Optional[int] = None,
                    correction: Optional[str] = None, game_id: Optional[int] = None) -> ChatFeedback:
    if not is_on(user):
        raise LearningOff()
    turn = db.query(ChatTurn).filter(ChatTurn.id == turn_id, ChatTurn.user_id == user.id).first()
    if turn is None:
        raise TurnNotFound(turn_id)
    if game_id is not None and db.get(Game, game_id) is None:
        game_id = None
    row = ChatFeedback(
        turn_id=turn.id, user_id=user.id, rating=rating if rating in (1, -1) else None,
        correction=(correction or "").strip()[:MAX_CORRECTION_CHARS] or None, correction_game_id=game_id,
    )
    db.add(row)
    db.commit()
    return row


def prune(db: Session, months: int) -> int:
    """Delete turns (and their feedback) older than `months`. Returns how many."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=30 * months)
    old = db.query(ChatTurn).filter(ChatTurn.created_at < cutoff.replace(tzinfo=None)).all()
    for turn in old:
        db.delete(turn)
    db.commit()
    from services import chat_pick_tracking
    for user_id in {uid for (uid,) in db.query(RecommendationDelivered.user_id).filter(
            RecommendationDelivered.context == chat_pick_tracking.CHAT_DELIVERY_CONTEXT).distinct().all()}:
        chat_pick_tracking.delete_chat_deliveries(db, user_id, before=cutoff.replace(tzinfo=None))
    return len(old)


def delete_thread(db: Session, user: User, thread_id: str) -> int:
    """Remove the thread's turns and the pick records it made in ONE
    transaction: either both go or neither does."""
    from services import chat_pick_tracking
    turns = db.query(ChatTurn).filter(ChatTurn.user_id == user.id, ChatTurn.thread_id == thread_id).all()
    for turn in turns:
        db.delete(turn)
    chat_pick_tracking.delete_chat_deliveries(db, user.id, thread_id=thread_id, commit=False)
    db.commit()
    return len(turns)


def delete_all(db: Session, user: User) -> dict:
    turns = db.query(ChatTurn).filter(ChatTurn.user_id == user.id).all()
    feedback = db.query(ChatFeedback).filter(ChatFeedback.user_id == user.id).count()
    for turn in turns:
        db.delete(turn)
    glossary = db.query(ChatGlossaryEntry).filter(ChatGlossaryEntry.user_id == user.id).delete()
    db.commit()
    from services import chat_pick_tracking
    deliveries = chat_pick_tracking.delete_chat_deliveries(db, user.id)
    return {"turns": len(turns), "feedback": feedback, "glossary": glossary, "deliveries": deliveries}


def status(db: Session, user: User) -> dict:
    """Counts only; never any text."""
    prune(db, RETENTION_MONTHS)
    return {
        "enabled": is_on(user),
        "turns": db.query(ChatTurn).filter(ChatTurn.user_id == user.id).count(),
        "feedback": db.query(ChatFeedback).filter(ChatFeedback.user_id == user.id).count(),
        "glossary": db.query(ChatGlossaryEntry).filter(ChatGlossaryEntry.user_id == user.id).count(),
        "retention_months": RETENTION_MONTHS,
    }


def export_rows(db: Session, user: User) -> list[dict]:
    """The turns for offline review. No user id, thread id or row id, and the
    date is the month only, so the file says nothing about who or when."""
    prune(db, RETENTION_MONTHS)
    out = []
    for turn in db.query(ChatTurn).filter(ChatTurn.user_id == user.id).order_by(ChatTurn.id).all():
        feedback = turn.feedback[-1] if turn.feedback else None
        game = db.get(Game, feedback.correction_game_id) if feedback and feedback.correction_game_id else None
        out.append({
            "question": turn.question, "answer": turn.answer, "source": turn.source,
            "dropped_sentences": turn.dropped_sentences, "selectors": turn.selectors, "model_ms": turn.model_ms,
            "rating": feedback.rating if feedback else None,
            "correction": feedback.correction if feedback else None,
            "correction_game": game.name if game else None,
            "month": turn.created_at.strftime("%Y-%m") if turn.created_at else None,
        })
    return out


def quality_report(db: Session, user: User) -> dict:
    """How the chat has been doing, as figures only: no question, answer or
    note text. It only reads; nothing is pruned or changed here.

    The rates are over answers the model wrote (not direct answers or
    notices), because those are the ones that can need correcting.
    corrected_rate: share where the checks removed at least one sentence,
    including answers that then fell back to facts. facts_only_rate: share
    that fell back to plain fact lines or "I couldn't answer that reliably".
    Thumbs count the latest thumb on each answer."""
    turns = db.query(ChatTurn).filter(ChatTurn.user_id == user.id).all()
    by_source = dict(sorted(Counter(t.source for t in turns).items()))
    modelled = [t for t in turns if t.source in ("model", "model_checked", "facts_only", "unreliable")]

    def rate(count: int) -> float:
        return round(count / len(modelled), 3) if modelled else 0.0

    latest_thumb: dict[int, int] = {}
    notes = 0
    for f in db.query(ChatFeedback).filter(ChatFeedback.user_id == user.id).order_by(ChatFeedback.id).all():
        if f.rating in (1, -1):
            latest_thumb[f.turn_id] = f.rating
        if f.correction:
            notes += 1
    selectors = Counter(name for t in turns for name in t.selectors.split(",") if name)
    return {
        "enabled": is_on(user),
        "turns": len(turns),
        "by_source": by_source,
        "corrected_rate": rate(sum(1 for t in modelled if t.dropped_sentences > 0)),
        "facts_only_rate": rate(sum(1 for t in modelled if t.source in ("facts_only", "unreliable"))),
        "thumbs_up": sum(1 for v in latest_thumb.values() if v == 1),
        "thumbs_down": sum(1 for v in latest_thumb.values() if v == -1),
        "notes": notes,
        "slowest_ms": sorted((t.model_ms for t in turns), reverse=True)[:5],
        "selectors": dict(sorted(selectors.items())),
    }


# Worst first. Used to order and label the questions worth turning into
# golden cases (backend/tests/chat/golden.py).
_REASON_ORDER = ["note", "thumbs_down", "unreliable", "facts_only", "model_checked"]


def golden_candidates(db: Session, user: User) -> list[dict]:
    """Distinct questions whose answers had trouble, worst first, for review
    offline. Each row is the question, why it is listed, the answer's kind, the
    player's note if any, and how often it was asked. Never the answer text or
    any id. The questions are the player's own words and may name games, so the
    file stays outside the repository until someone has reviewed it. It only reads;
    nothing is pruned here."""
    rows: dict[str, dict] = {}
    for turn in db.query(ChatTurn).filter(ChatTurn.user_id == user.id).order_by(ChatTurn.id).all():
        note = next((f.correction for f in reversed(turn.feedback) if f.correction), None)
        down = any(f.rating == -1 for f in turn.feedback)
        if note:
            reason = "note"
        elif down:
            reason = "thumbs_down"
        elif turn.source in ("unreliable", "facts_only", "model_checked"):
            reason = turn.source
        else:
            continue
        row = rows.setdefault(turn.question, {"question": turn.question, "reason": reason, "source": turn.source, "note": note, "count": 0})
        row["count"] += 1
        if _REASON_ORDER.index(reason) < _REASON_ORDER.index(row["reason"]):
            row.update(reason=reason, source=turn.source, note=note or row["note"])
    return sorted(rows.values(), key=lambda r: (_REASON_ORDER.index(r["reason"]), -r["count"], r["question"]))
