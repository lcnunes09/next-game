from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from sqlalchemy.orm import Session, joinedload
from typing import Optional

from database import get_db
from models import User, UserGame, Game
from schemas import UserGameRead, UserGameUpdate

router = APIRouter()


def get_user_or_404(steam_id: str, db: Session) -> User:
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found. Please sync library first.")
    return user


@router.get("/{steam_id}", response_model=list[UserGameRead])
def get_library(
    steam_id: str,
    status: Optional[str] = None,
    genre: Optional[str] = None,
    game_mode: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = Query("playtime", enum=["playtime", "name", "rating", "last_played"]),
    limit: int = Query(100, le=500),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    user = get_user_or_404(steam_id, db)

    query = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .filter(UserGame.user_id == user.id)
    )

    if status:
        query = query.filter(UserGame.status == status)
    if search:
        query = query.join(Game).filter(Game.name.ilike(f"%{search}%"))
    if genre:
        query = query.join(Game).filter(Game.genres.any(genre))
    if game_mode:
        query = query.join(Game).filter(Game.game_modes.any(game_mode))

    if sort_by == "playtime":
        query = query.order_by(UserGame.playtime_minutes.desc())
    elif sort_by == "name":
        query = query.join(Game).order_by(Game.name.asc())
    elif sort_by == "rating":
        query = query.order_by(UserGame.personal_rating.desc().nullslast())
    elif sort_by == "last_played":
        query = query.order_by(UserGame.last_played.desc().nullslast())

    return query.offset(offset).limit(limit).all()


@router.get("/{steam_id}/game/{steam_appid}", response_model=UserGameRead)
def get_user_game(steam_id: str, steam_appid: int, db: Session = Depends(get_db)):
    user = get_user_or_404(steam_id, db)
    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .join(Game)
        .filter(UserGame.user_id == user.id, Game.steam_appid == steam_appid)
        .first()
    )
    if not ug:
        raise HTTPException(status_code=404, detail="Game not in library")
    return ug


@router.patch("/{steam_id}/game/{steam_appid}", response_model=UserGameRead)
def update_user_game(
    steam_id: str,
    steam_appid: int,
    update: UserGameUpdate,
    db: Session = Depends(get_db),
):
    user = get_user_or_404(steam_id, db)
    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .join(Game)
        .filter(UserGame.user_id == user.id, Game.steam_appid == steam_appid)
        .first()
    )
    if not ug:
        raise HTTPException(status_code=404, detail="Game not in library")

    if update.status is not None:
        if update.status not in ("backlog", "playing", "played"):
            raise HTTPException(status_code=422, detail="Invalid status")
        ug.status = update.status
    if update.personal_rating is not None:
        if not 1 <= update.personal_rating <= 10:
            raise HTTPException(status_code=422, detail="Rating must be 1-10")
        ug.personal_rating = update.personal_rating
    if update.notes is not None:
        ug.notes = update.notes

    db.commit()
    db.refresh(ug)
    return ug


@router.post("/{steam_id}/sync")
def trigger_sync(steam_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Queue a library sync. Returns immediately; sync runs in background."""
    from tasks.sync_tasks import sync_library_task
    sync_library_task.delay(steam_id)
    return {"status": "queued", "steam_id": steam_id}
