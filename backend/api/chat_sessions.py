"""
Persistent chat session storage.
Each session belongs to a user and contains a JSON array of messages.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from typing import Optional

from database import get_db
from api.deps import current_steam_id
from models import User, ChatSession

router = APIRouter()


class ChatSessionWrite(BaseModel):
    id: str
    title: str = "New chat"
    messages: list = []


class ChatSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    messages: list
    created_at: datetime
    updated_at: datetime


def _get_user(steam_id: str, db: Session) -> User:
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.get("", response_model=list[ChatSessionRead])
def list_sessions(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    user = _get_user(steam_id, db)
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
    steam_id: str = Depends(current_steam_id),
):
    user = _get_user(steam_id, db)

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
def delete_session(session_id: str, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    user = _get_user(steam_id, db)
    db.query(ChatSession).filter(
        ChatSession.id == session_id,
        ChatSession.user_id == user.id,
    ).delete()
    db.commit()
