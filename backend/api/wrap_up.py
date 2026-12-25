"""Year wrap-up endpoint (specs/year-wrap-up.md)."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api.deps import current_user
from database import get_db
from models import User
from schemas import WrapUpRead
from services import time_zone, wrap_up

router = APIRouter()

#: Earliest year a wrap-up can be asked for; before this no platform data exists.
_MIN_YEAR = 2000


@router.get("", response_model=WrapUpRead)
def get_wrap_up(
    year: Optional[int] = Query(None, description="Defaults to the current year."),
    platforms: Optional[str] = Query(
        None, description="Comma-separated: playstation, xbox, steam, nintendo. Defaults to all four."
    ),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    chosen_year = year if year is not None else date.today().year
    if not _MIN_YEAR <= chosen_year <= date.today().year:
        raise HTTPException(status_code=422, detail="year is out of range")

    requested = None
    if platforms is not None:
        # An empty value means "no filter", the same as leaving it out.
        requested = [p.strip().lower() for p in platforms.split(",") if p.strip()] or None
        unknown = sorted(set(requested or []) - set(wrap_up.GROUPS))
        if unknown:
            raise HTTPException(status_code=422, detail=f"unknown platform: {', '.join(unknown)}")

    zone = time_zone.zone_name(user.time_zone)
    games, events, snapshots, first_weeks = wrap_up.load_rows(db, user, chosen_year)
    return wrap_up.build_wrap_up(games, events, chosen_year, requested, snapshots, first_weeks,
                                  time_zone=zone, changes=wrap_up.load_changes(db, user, chosen_year, zone))
