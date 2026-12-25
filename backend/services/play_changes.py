"""Play-change log (specs/year-wrap-up-truthful-data.md).

Platforms report only a lifetime total. After a platform sync, a total that grew
past the game's baseline is written down with the window since the previous
check. Nothing is estimated or back-filled:

- a game seen for the first time (or for the first time on a platform that was
  just linked) only sets its baseline;
- the baseline is the highest total seen, so a dip and recovery logs nothing;
- an unknown total adds nothing, and Switch minutes are never stored;
- forgetting a platform or merging a game drops its baselines, so a different
  account's totals or a merged total start clean.

If two syncs of one platform ever ran at once, the unique baseline row makes the
second one fail and roll back with its snapshot; the platform's sync claim
(services/sync_state.py) keeps that from happening in practice.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from models import PlayBaseline, PlayChange, User

#: A change counts as a play day only when the window since the check was this many days or fewer.
DAY_LEVEL_MAX_GAP_DAYS = 2


def is_play_day(change: PlayChange) -> bool:
    """True when the window was short enough to place the play on its observed day."""
    return change.days_since_check <= DAY_LEVEL_MAX_GAP_DAYS


def _naive(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc).replace(tzinfo=None) if moment.tzinfo else moment


def record_changes(
    db: Session, user: User, platform: str, moment: datetime,
    current: dict[tuple[int, str], Optional[int]],
) -> int:
    """Log every game of ``platform`` whose minutes passed its baseline, then move the baselines.

    ``current`` maps (game, platform) to the lifetime minutes just synced. Returns the rows added.
    """
    when = _naive(moment)
    wanted = {key: minutes for key, minutes in current.items() if key[1] == platform and minutes is not None}
    baselines = {
        row.game_id: row
        for row in db.query(PlayBaseline).filter_by(user_id=user.id, platform=platform).all()
    }
    added = 0
    for (game_id, _), minutes in wanted.items():
        baseline = baselines.get(game_id)
        if baseline is None:
            db.add(PlayBaseline(user_id=user.id, game_id=game_id, platform=platform, minutes=minutes, checked_at=when))
            continue
        if minutes > baseline.minutes:
            seconds = max((when - baseline.checked_at).total_seconds(), 0)
            db.add(PlayChange(
                user_id=user.id, game_id=game_id, platform=platform, observed_on=when.date(),
                minutes_gained=minutes - baseline.minutes, window_start=baseline.checked_at,
                days_since_check=max(1, math.ceil(seconds / 86400)), recorded_at=when,
            ))
            added += 1
            baseline.minutes = minutes
        baseline.checked_at = when
    db.flush()
    return added


def forget_platform(db: Session, user: User, platform: str) -> None:
    """Drop one platform's baselines, for example when its account is unlinked. The caller commits."""
    db.query(PlayBaseline).filter_by(user_id=user.id, platform=platform).delete(synchronize_session=False)
    db.flush()


def forget_game(db: Session, game_id: int) -> None:
    """Drop every baseline of one game, for example when it was merged into another. The caller commits."""
    db.query(PlayBaseline).filter_by(game_id=game_id).delete(synchronize_session=False)
    db.flush()


def counts(db: Session, user: User) -> dict:
    return {"rows": db.query(PlayChange).filter_by(user_id=user.id).count()}


def delete_all(db: Session, user: User) -> int:
    """Remove this user's log and baselines. The caller commits."""
    removed = db.query(PlayChange).filter_by(user_id=user.id).delete(synchronize_session=False)
    removed += db.query(PlayBaseline).filter_by(user_id=user.id).delete(synchronize_session=False)
    db.flush()
    return removed
