from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from api.deps import current_steam_id, current_user
from models import User
from schemas import TimeZoneUpdate, UserRead
import platforms
from services import sync_state, time_zone

router = APIRouter()


@router.get("", response_model=UserRead)
def get_user(db: Session = Depends(get_db), user: User = Depends(current_user)):
    # Both the Steam id and last_sync_at belong to the linked account now
    account = sync_state.get_account(db, user.id, platforms.STEAM)
    return UserRead(
        id=user.id,
        steam_id=account.platform_user_id if account else None,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        created_at=user.created_at,
        last_sync_at=account.last_sync_at if account else None,
        time_zone=time_zone.zone_name(user.time_zone),
    )


@router.put("/time-zone", response_model=UserRead)
def set_time_zone(body: TimeZoneUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Save the zone the year wrap-up uses to cut days (specs/year-wrap-up-truthful-data.md)."""
    if not time_zone.is_valid(body.time_zone):
        raise HTTPException(status_code=422, detail="time_zone must be an IANA zone name such as Europe/Lisbon")
    user.time_zone = body.time_zone
    db.commit()
    return get_user(db=db, user=user)


@router.delete("", status_code=204)
def delete_account(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id), user: User = Depends(current_user)):
    """Delete user and all associated data (library, recommendations)."""
    db.delete(user)  # cascade deletes user_games and recommendations
    db.commit()
