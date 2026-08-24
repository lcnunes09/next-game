from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import User
from schemas import UserRead
import platforms
from services import sync_state

router = APIRouter()


@router.get("/{steam_id}", response_model=UserRead)
def get_user(steam_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # last_sync_at belongs to the linked account, not the user
    account = sync_state.get_account(db, user.id, platforms.STEAM)
    return UserRead(
        id=user.id,
        steam_id=user.steam_id,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        created_at=user.created_at,
        last_sync_at=account.last_sync_at if account else None,
    )


@router.delete("/{steam_id}", status_code=204)
def delete_account(steam_id: str, db: Session = Depends(get_db)):
    """Delete user and all associated data (library, recommendations)."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    db.delete(user)  # cascade deletes user_games and recommendations
    db.commit()
