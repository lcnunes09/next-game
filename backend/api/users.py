from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime

from database import get_db
from models import User
from schemas import UserRead

router = APIRouter()


@router.get("/{steam_id}", response_model=UserRead)
def get_user(steam_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.get("/{steam_id}/exists")
def user_exists(steam_id: str, db: Session = Depends(get_db)):
    exists = db.query(User).filter(User.steam_id == steam_id).first() is not None
    return {"exists": exists}
