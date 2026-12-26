"""
Which per-game requests were read last, so a capped run can carry on later.

A big library cannot be read in one run under the call caps
(specs/platform-call-safety.md, Phase 3). Each run reads never-fetched titles
first, then the ones read longest ago, so repeated runs cover everything before
any title is read twice.
"""
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional, TypeVar

from sqlalchemy.orm import Session

from models import PlatformFetchLog

T = TypeVar("T")

_NEVER = datetime.min.replace(tzinfo=timezone.utc)


def resume_order(items: Iterable[T], fetched_at: dict[str, datetime], *, key: Callable[[T], str]) -> list[T]:
    """Never-fetched first, then oldest first. Ties keep their original order."""
    def rank(item: T) -> datetime:
        stamp = fetched_at.get(key(item))
        if stamp is None:
            return _NEVER
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)

    return sorted(items, key=rank)


def last_fetched(db: Session, user_id: int, service: str) -> dict[str, datetime]:
    rows = db.query(PlatformFetchLog).filter(
        PlatformFetchLog.user_id == user_id, PlatformFetchLog.service == service
    ).all()
    return {row.item_key: row.fetched_at for row in rows}


def mark_fetched(db: Session, user_id: int, service: str, keys: Iterable[str],
                 *, now: Optional[datetime] = None) -> None:
    """Record that these items were read now. The caller commits."""
    stamp = now or datetime.now(timezone.utc)
    wanted = list(dict.fromkeys(keys))
    if not wanted:
        return
    existing = {
        row.item_key: row
        for row in db.query(PlatformFetchLog).filter(
            PlatformFetchLog.user_id == user_id,
            PlatformFetchLog.service == service,
            PlatformFetchLog.item_key.in_(wanted),
        )
    }
    for key in wanted:
        row = existing.get(key)
        if row is None:
            db.add(PlatformFetchLog(user_id=user_id, service=service, item_key=key, fetched_at=stamp))
        else:
            row.fetched_at = stamp
