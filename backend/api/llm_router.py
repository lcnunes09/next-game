from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import User, UserGame, Game
from schemas import ChatMessage, ChatResponse
from llm.ollama_client import chat, mood_search

router = APIRouter()


@router.post("/{steam_id}/chat", response_model=ChatResponse)
def gaming_chat(steam_id: str, body: ChatMessage, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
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


@router.post("/{steam_id}/mood", response_model=ChatResponse)
def mood_game_search(steam_id: str, body: ChatMessage, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    library_games = None
    if user:
        library_games = (
            db.query(Game)
            .join(UserGame)
            .filter(UserGame.user_id == user.id)
            .all()
        )
    response = mood_search(body.message, library_games)
    return ChatResponse(response=response)
