"""
Persistent chat session storage.
Each session belongs to a user and contains a JSON array of messages.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from typing import Optional

from database import get_db
from api.deps import current_user
from models import User, ChatSession
from services import chat_learning

router = APIRouter()


#: A thread is stored whole as JSON on every save, so it is bounded.
MAX_SESSION_MESSAGES = 500
MAX_TITLE_CHARS = 200


class ChatSessionWrite(BaseModel):
    id: str
    title: str = Field(default="New chat", max_length=MAX_TITLE_CHARS)
    messages: list = Field(default=[], max_length=MAX_SESSION_MESSAGES)


class ChatSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    messages: list
    created_at: datetime
    updated_at: datetime


@router.get("", response_model=list[ChatSessionRead])
def list_sessions(db: Session = Depends(get_db), user: User = Depends(current_user)):
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.user_id == user.id)
        .order_by(ChatSession.updated_at.desc())
        .all()
    )
    return [
        ChatSessionRead(
            id=s.id,
            title=s.title or "New chat",
            messages=json.loads(s.messages or "[]"),
            created_at=s.created_at or datetime.now(timezone.utc),
            updated_at=s.updated_at or datetime.now(timezone.utc),
        )
        for s in sessions
    ]


@router.put("/{session_id}", response_model=ChatSessionRead)
def upsert_session(
    session_id: str,
    body: ChatSessionWrite,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):

    session = db.query(ChatSession).filter(
        ChatSession.id == session_id,
        ChatSession.user_id == user.id,
    ).first()

    now = datetime.now(timezone.utc)
    messages_json = json.dumps(body.messages)

    if session:
        session.title = body.title
        session.messages = messages_json
        session.updated_at = now
    else:
        session = ChatSession(
            id=session_id,
            user_id=user.id,
            title=body.title,
            messages=messages_json,
            created_at=now,
            updated_at=now,
        )
        db.add(session)

    db.commit()
    db.refresh(session)

    return ChatSessionRead(
        id=session.id,
        title=session.title or "New chat",
        messages=json.loads(session.messages or "[]"),
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    # The turns kept for learning go with the thread (services.chat_learning).
    chat_learning.delete_thread(db, user, session_id)
    db.query(ChatSession).filter(
        ChatSession.id == session_id,
        ChatSession.user_id == user.id,
    ).delete()
    db.commit()
