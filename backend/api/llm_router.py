from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from api.deps import current_steam_id
from models import User, UserGame, Game
from schemas import ChatMessage, ChatResponse
from llm.ollama_client import chat, mood_search

router = APIRouter()


@router.post("/chat", response_model=ChatResponse)
def gaming_chat(body: ChatMessage, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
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


@router.post("/mood", response_model=ChatResponse)
def mood_game_search(body: ChatMessage, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    player_profile = None

    if user:
        # Top played (name, hours)
        played_rows = (
            db.query(Game, UserGame.playtime_minutes)
            .join(UserGame, UserGame.game_id == Game.id)
            .filter(UserGame.user_id == user.id, UserGame.playtime_minutes > 0)
            .order_by(UserGame.playtime_minutes.desc())
            .limit(15)
            .all()
        )
        played = [(g.name, round(mins / 60)) for g, mins in played_rows]

        # Favorites
        fav_rows = (
            db.query(Game)
            .join(UserGame, UserGame.game_id == Game.id)
            .filter(UserGame.user_id == user.id, UserGame.is_favorite.is_(True))
            .all()
        )
        favorites = [g.name for g in fav_rows]

        # Backlog (unplayed, not hidden) with genres
        backlog_rows = (
            db.query(Game, UserGame)
            .join(UserGame, UserGame.game_id == Game.id)
            .filter(
                UserGame.user_id == user.id,
                UserGame.playtime_minutes == 0,
                UserGame.hidden.is_(False),
            )
            .order_by(Game.igdb_rating.desc().nullslast())
            .all()
        )
        backlog = [
            (g.name, ", ".join((g.genres or [])[:2]))
            for g, _ in backlog_rows
        ]

        player_profile = {"played": played, "favorites": favorites, "backlog": backlog}

    response = mood_search(body.message, player_profile)
    return ChatResponse(response=response)
