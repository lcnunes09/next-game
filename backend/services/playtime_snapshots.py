"""Weekly playtime snapshots (specs/playtime-snapshots.md).

Platforms report only a lifetime total per game. Recording that total once a
week, and again after each platform sync, is what later lets the wrap-up work
out hours per month and per year. Nothing here estimates anything: a platform
that reports no minutes is stored as null, Switch minutes are never stored,
and nothing is back-filled for weeks before the first run.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

import platforms
from models import PlaytimeSnapshot, User, UserGame, UserGameSource
from services import play_changes

#: Platforms whose minutes are never recorded (owner decision, spec section 2).
NO_MINUTES_PLATFORMS = frozenset({platforms.SWITCH})

_FIELDS = ("playtime_minutes", "playtime_2weeks", "last_played", "synced_at")


def week_start_for(moment: datetime) -> date:
    """The Monday (UTC) of the week the moment falls in. A naive time is UTC."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    day = moment.date()
    return day - timedelta(days=day.weekday())


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    """Compare times without time zones: the database column stores none."""
    if value is None:
        return None
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def _norm(value):
    """A value as it compares in the database: times without a zone."""
    return _naive(value) if isinstance(value, datetime) else value


def _latest(values: list[Optional[datetime]]) -> Optional[datetime]:
    known = [_naive(v) for v in values if v is not None]
    return max(known) if known else None


def _collect(db: Session, user: User, platform: Optional[str]) -> dict[tuple[int, str], dict]:
    """The current state per (game, platform), skipping anything never played."""
    query = (
        db.query(UserGame.game_id, UserGameSource)
        .join(UserGameSource, UserGameSource.user_game_id == UserGame.id)
        .filter(UserGame.user_id == user.id)
    )
    if platform is not None:
        query = query.filter(UserGameSource.platform == platform)

    grouped: dict[tuple[int, str], list[UserGameSource]] = {}
    for game_id, source in query.all():
        grouped.setdefault((game_id, source.platform), []).append(source)

    state: dict[tuple[int, str], dict] = {}
    for key, sources in grouped.items():
        minutes = [s.playtime_minutes for s in sources if s.playtime_minutes is not None]
        two_weeks = [
            int((s.platform_extra or {}).get("playtime_2weeks") or 0)
            for s in sources
            if (s.platform_extra or {}).get("playtime_2weeks") is not None
        ]
        row = {
            "playtime_minutes": sum(minutes) if minutes and key[1] not in NO_MINUTES_PLATFORMS else None,
            "playtime_2weeks": sum(two_weeks) if two_weeks else None,
            "last_played": _latest([s.last_played for s in sources]),
            "synced_at": _latest([s.synced_at for s in sources]),
        }
        played = (sum(minutes) > 0 if minutes else False) or (row["playtime_2weeks"] or 0) > 0
        if played or row["last_played"] is not None:
            state[key] = row
    return state


def _latest_minutes(db: Session, user: User, platform: str, week: date) -> dict[tuple[int, str], Optional[int]]:
    """Each game's lifetime minutes as of its newest snapshot up to this week, for one platform."""
    newest = (
        db.query(PlaytimeSnapshot.game_id, func.max(PlaytimeSnapshot.week_start).label("week_start"))
        .filter(PlaytimeSnapshot.user_id == user.id, PlaytimeSnapshot.platform == platform,
                PlaytimeSnapshot.week_start <= week)
        .group_by(PlaytimeSnapshot.game_id)
        .subquery()
    )
    rows = (
        db.query(PlaytimeSnapshot.game_id, PlaytimeSnapshot.platform, PlaytimeSnapshot.playtime_minutes)
        .filter(PlaytimeSnapshot.user_id == user.id, PlaytimeSnapshot.platform == platform)
        .join(newest, (PlaytimeSnapshot.game_id == newest.c.game_id)
              & (PlaytimeSnapshot.week_start == newest.c.week_start))
        .all()
    )
    return {(game_id, plat): minutes for game_id, plat, minutes in rows}


def record_week(db: Session, user: User, *, platform: Optional[str] = None,
                now: Optional[datetime] = None) -> int:
    """Write or refresh this week's rows. Returns how many rows were added or
    changed; a repeat run in the same week with nothing new returns 0 and
    leaves every row, including its recorded_at, as it was. The caller commits."""
    moment = now or datetime.now(timezone.utc)
    week = week_start_for(moment)
    existing_query = db.query(PlaytimeSnapshot).filter_by(user_id=user.id, week_start=week)
    if platform is not None:
        existing_query = existing_query.filter_by(platform=platform)
    existing = {(row.game_id, row.platform): row for row in existing_query.all()}

    state = _collect(db, user, platform)
    # Only a sync-driven call (one platform) is a fresh look at a platform; the
    # weekly job re-reads stored data and must not look like a check.
    previous = _latest_minutes(db, user, platform, week) if platform is not None else {}

    changed = 0
    for key, values in state.items():
        row = existing.get(key)
        if row is None:
            db.add(PlaytimeSnapshot(user_id=user.id, game_id=key[0], platform=key[1], week_start=week,
                                    recorded_at=_naive(moment), **values))
            changed += 1
        elif any(_norm(getattr(row, f)) != _norm(values[f]) for f in _FIELDS):
            for field in _FIELDS:
                setattr(row, field, values[field])
            row.recorded_at = _naive(moment)
            changed += 1
    if platform is not None:
        play_changes.record_changes(
            db, user, platform, moment, previous,
            {key: values["playtime_minutes"] for key, values in state.items()},
        )
    db.flush()
    return changed


def snapshot_counts(db: Session, user: User) -> dict:
    """How much history there is, without exposing any game."""
    rows, weeks, first, last = (
        db.query(
            func.count(PlaytimeSnapshot.id),
            func.count(func.distinct(PlaytimeSnapshot.week_start)),
            func.min(PlaytimeSnapshot.week_start),
            func.max(PlaytimeSnapshot.week_start),
        )
        .filter(PlaytimeSnapshot.user_id == user.id)
        .one()
    )
    return {"rows": rows, "weeks": weeks, "first_week": first, "last_week": last}


def recorded_weeks(db: Session, user: User) -> list[date]:
    """The distinct weeks that have at least one row, oldest first."""
    rows = (
        db.query(PlaytimeSnapshot.week_start)
        .filter(PlaytimeSnapshot.user_id == user.id)
        .distinct()
        .order_by(PlaytimeSnapshot.week_start)
        .all()
    )
    return [week for (week,) in rows]


def delete_all(db: Session, user: User) -> int:
    """Remove this user's whole history. The caller commits."""
    removed = db.query(PlaytimeSnapshot).filter_by(user_id=user.id).delete(synchronize_session=False)
    db.flush()
    return removed
