from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
from collections import Counter

from database import get_db
from models import User, UserGame, Game
from schemas import LibraryStats

router = APIRouter()


@router.get("/{steam_id}", response_model=LibraryStats)
def get_stats(steam_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user_games = (
        db.query(UserGame)
        .join(Game)
        .filter(UserGame.user_id == user.id)
        .all()
    )

    total_games = len(user_games)
    total_playtime_hours = sum(ug.playtime_minutes for ug in user_games) / 60
    played_count = sum(1 for ug in user_games if ug.status == "played")
    playing_count = sum(1 for ug in user_games if ug.status == "playing")
    backlog_count = sum(1 for ug in user_games if ug.status == "backlog")

    genre_counter: Counter = Counter()
    for ug in user_games:
        if ug.game and ug.game.genres:
            for g in ug.game.genres:
                genre_counter[g] += 1

    top_genres = [{"genre": g, "count": c} for g, c in genre_counter.most_common(10)]

    games_with_ach = [ug for ug in user_games if ug.achievement_count > 0]
    avg_ach = (
        sum(ug.achievement_score for ug in games_with_ach) / len(games_with_ach)
        if games_with_ach else 0.0
    )

    return LibraryStats(
        total_games=total_games,
        total_playtime_hours=round(total_playtime_hours, 1),
        played_count=played_count,
        backlog_count=backlog_count,
        playing_count=playing_count,
        top_genres=top_genres,
        avg_achievement_completion=round(avg_ach, 1),
    )
