"""Play-change log (specs/year-wrap-up-truthful-data.md).

Platforms report only a lifetime total. After a platform sync, a total that grew
since the previous check is written down with how long that window was. Nothing
is estimated or back-filled: a first check only sets the baseline, an unknown or
shrinking total adds nothing, and Switch minutes are never stored.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from models import PlayChange, PlaytimeCheck, User

#: A change counts as a play day only when the window since the last check was this short.
DAY_LEVEL_MAX_GAP_DAYS = 2


def is_play_day(change: PlayChange) -> bool:
    """True when the window was short enough to place the play on its observed day."""
    return change.days_since_check is not None and change.days_since_check <= DAY_LEVEL_MAX_GAP_DAYS


def _naive(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc).replace(tzinfo=None) if moment.tzinfo else moment


def last_checks(db: Session, user: User, platform: str) -> Optional[datetime]:
    row = db.query(PlaytimeCheck).filter_by(user_id=user.id, platform=platform).first()
    return row.checked_at if row else None


def record_changes(
    db: Session, user: User, platform: str, moment: datetime,
    previous: dict[tuple[int, str], Optional[int]], current: dict[tuple[int, str], Optional[int]],
) -> int:
    """Log every game of ``platform`` whose minutes grew, then mark the platform checked.

    ``previous`` and ``current`` map (game, platform) to lifetime minutes. Returns the rows added.
    """
    when = _naive(moment)
    checked = last_checks(db, user, platform)
    gap = (when.date() - checked.date()).days if checked else None
    added = 0
    for key, minutes in current.items():
        before = previous.get(key)
        if key[1] != platform or minutes is None or before is None or minutes <= before:
            continue
        db.add(PlayChange(user_id=user.id, game_id=key[0], platform=platform, observed_on=when.date(),
                          minutes_gained=minutes - before, days_since_check=gap, recorded_at=when))
        added += 1
    row = db.query(PlaytimeCheck).filter_by(user_id=user.id, platform=platform).first()
    if row is None:
        db.add(PlaytimeCheck(user_id=user.id, platform=platform, checked_at=when))
    else:
        row.checked_at = when
    db.flush()
    return added


def counts(db: Session, user: User) -> dict:
    return {"rows": db.query(PlayChange).filter_by(user_id=user.id).count()}


def delete_all(db: Session, user: User) -> int:
    """Remove this user's log and check times. The caller commits."""
    removed = db.query(PlayChange).filter_by(user_id=user.id).delete(synchronize_session=False)
    removed += db.query(PlaytimeCheck).filter_by(user_id=user.id).delete(synchronize_session=False)
    db.flush()
    return removed
