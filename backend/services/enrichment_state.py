"""Retry cap, back-off and stored state for the IGDB and HowLongToBeat lookups.

A lookup that finds nothing is stamped (``*_enriched_at``) and settles. A lookup
that *raises* used to leave no trace, so the same games were retried every hour
for ever and a game's detail view stayed on placeholders. This module records
the failures so they back off and finally stop. Rules: specs/enrichment-retry.md.

Only the exception class name is stored. A message can carry a URL or a key.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from sqlalchemy.orm import Session

from models import Game

SOURCES = ("igdb", "hltb")
Source = Literal["igdb", "hltb"]
State = Literal["ok", "retrying", "gave_up"]

#: The fifth failed try gives up.
MAX_ATTEMPTS = 5
#: Wait after the 1st, 2nd, 3rd and 4th failure.
BACKOFF = (timedelta(minutes=15), timedelta(hours=1), timedelta(hours=4), timedelta(hours=12))


def _now() -> datetime:
    # The columns are naive UTC, like igdb_enriched_at.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _check(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"unknown lookup: {source!r}")


def is_due(game: Game, source: Source, now: Optional[datetime] = None) -> bool:
    """False while the game waits for its next allowed attempt."""
    _check(source)
    waiting_until = getattr(game, f"{source}_next_attempt_at")
    return waiting_until is None or waiting_until <= (now or _now())


def record_failure(
    db: Session, game: Game, source: Source, error: BaseException | str, now: Optional[datetime] = None
) -> Literal["retry", "gave_up"]:
    """Count one failed lookup, schedule the next try, or give up on the fifth.

    Giving up stamps the lookup as attempted, which every reader already treats
    as "settled": the game stops loading and no job picks it up again until
    someone asks (``retry_now``). Commits.
    """
    _check(source)
    now = now or _now()
    attempts = (getattr(game, f"{source}_attempts") or 0) + 1
    setattr(game, f"{source}_attempts", attempts)
    setattr(game, f"{source}_last_error", (error if isinstance(error, str) else type(error).__name__)[:100])
    if attempts >= MAX_ATTEMPTS:
        setattr(game, f"{source}_next_attempt_at", None)
        setattr(game, f"{source}_enriched_at", now)
        if source == "igdb" and game.igdb_match_method is None:
            game.igdb_match_method = "none"
        outcome = "gave_up"
    else:
        setattr(game, f"{source}_next_attempt_at", now + BACKOFF[attempts - 1])
        outcome = "retry"
    db.commit()
    return outcome


def record_success(game: Game, source: Source) -> None:
    """Forget earlier failures once the lookup answered. The caller commits."""
    _check(source)
    setattr(game, f"{source}_attempts", 0)
    setattr(game, f"{source}_next_attempt_at", None)
    setattr(game, f"{source}_last_error", None)


def state(game: Game) -> State:
    """``gave_up`` when a lookup was stopped after its failures, ``retrying``
    while failures are recorded and the lookup is still pending, else ``ok``."""
    retrying = False
    for source in SOURCES:
        if not getattr(game, f"{source}_last_error"):
            continue
        if (getattr(game, f"{source}_attempts") or 0) >= MAX_ATTEMPTS:
            return "gave_up"
        if getattr(game, f"{source}_enriched_at") is None:
            retrying = True
    return "retrying" if retrying else "ok"


def retry_now(db: Session, game: Game, force: bool = False) -> list[str]:
    """Put the lookups that need it back to "never tried"; returns which ones.

    Only a lookup with a recorded failure, or one not settled yet, is reset. A
    lookup that settled (a match, a hand-linked match, a plain "no match") is
    left alone, because asking again would re-match automatically and could
    replace a match someone linked by hand. ``force`` (the command line, which
    names the game on purpose) resets both. Commits.
    """
    reset = []
    for source in SOURCES:
        needs = (
            getattr(game, f"{source}_last_error") is not None
            or getattr(game, f"{source}_enriched_at") is None
        )
        if not (needs or force):
            continue
        record_success(game, source)
        setattr(game, f"{source}_enriched_at", None)
        if source == "hltb":
            game.hltb_listed_no_data = None
        reset.append(source)
    db.commit()
    return reset


def stuck_games(db: Session) -> list[dict]:
    """Games worth a look: failing, given up on, or with no IGDB match. Counts
    and names only; the error is a class name, never a message."""
    from sqlalchemy import or_, select

    from models import UserGame

    owned = select(UserGame.game_id).distinct().scalar_subquery()
    candidates = (
        db.query(Game)
        .filter(or_(
            Game.igdb_last_error.isnot(None),
            Game.hltb_last_error.isnot(None),
            # A plain "no match" only matters for a game someone owns.
            (Game.igdb_match_method == "none") & Game.id.in_(owned),
        ))
        .order_by(Game.name)
        .all()
    )
    rows = []
    for game in candidates:
        current = state(game)
        no_match = game.igdb_enriched_at is not None and game.igdb_match_method == "none" and current == "ok"
        if current == "ok" and not no_match:
            continue
        rows.append({
            "id": game.id,
            "name": game.name,
            "state": "no_match" if no_match else current,
            "igdb_attempts": game.igdb_attempts or 0,
            "hltb_attempts": game.hltb_attempts or 0,
            "last_error": game.igdb_last_error or game.hltb_last_error,
            "next_attempt_at": min(
                (t for t in (game.igdb_next_attempt_at, game.hltb_next_attempt_at) if t), default=None
            ),
        })
    return rows
