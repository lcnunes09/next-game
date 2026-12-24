"""Switch play days (specs/playtime-snapshots.md, Phase 3).

The Switch service reports minutes per day. Hours are not wanted (owner
decision), but the days are: each day a game was played is kept as one row
with no minutes, so a calendar and streaks can include Switch. Days are only
added, never removed, because the service may stop returning older days.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import SwitchPlayDay, User


def record_days(db: Session, user: User, game_id: int, days: Iterable[date]) -> int:
    """Add the days not yet recorded for this game. Returns how many were added.
    The caller commits."""
    wanted = set(days)
    if not wanted:
        return 0
    known = {
        d for (d,) in db.query(SwitchPlayDay.play_date).filter(
            SwitchPlayDay.user_id == user.id, SwitchPlayDay.game_id == game_id,
            SwitchPlayDay.play_date.in_(wanted),
        )
    }
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for day in sorted(wanted - known):
        db.add(SwitchPlayDay(user_id=user.id, game_id=game_id, play_date=day, recorded_at=now))
    db.flush()
    return len(wanted - known)


def counts(db: Session, user: User) -> dict:
    """How many days are recorded and which span they cover, without any game."""
    days, first, last = (
        db.query(func.count(SwitchPlayDay.id), func.min(SwitchPlayDay.play_date), func.max(SwitchPlayDay.play_date))
        .filter(SwitchPlayDay.user_id == user.id)
        .one()
    )
    return {"days": days, "first_day": first, "last_day": last}


def delete_all(db: Session, user: User) -> int:
    """Remove this user's recorded days. The caller commits."""
    removed = db.query(SwitchPlayDay).filter_by(user_id=user.id).delete(synchronize_session=False)
    db.flush()
    return removed
