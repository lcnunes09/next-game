"""
Shared game-matching for subscription catalog syncs (Game Pass, PS Plus).

Deliberately shallow: find an existing Game by exact (case-insensitive) name,
or create a bare row exactly like xbox_sync.upsert_game / psn_sync.upsert_game
already do. IGDB metadata then arrives for free via the existing hourly
enrich_igdb_task, which enriches any Game with igdb_enriched_at IS NULL
regardless of where it came from — no need for a subscription sync to call
IGDB search itself. A same-titled row that turns out to be a different game
is exactly what services/game_merge.py's conflict guard already exists to
catch; sync-time matching doesn't need to be more precise than Xbox/PSN sync
already is.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Game, SubscriptionCatalogEntry


def find_or_create_game(db: Session, title: str) -> Game:
    game = db.query(Game).filter(func.lower(Game.name) == title.lower()).first()
    if game:
        return game
    game = Game(name=title)
    db.add(game)
    db.flush()
    return game


def upsert_entry(
    db: Session, game: Game, source: str, run_started_at: datetime, user_id: Optional[int] = None
) -> None:
    """user_id=None for global sources (Game Pass); set for account-scoped
    ones (PS Plus) — see SubscriptionCatalogEntry's docstring."""
    entry = (
        db.query(SubscriptionCatalogEntry)
        .filter_by(game_id=game.id, source=source, user_id=user_id)
        .first()
    )
    if entry:
        entry.last_seen_at = run_started_at
    else:
        db.add(SubscriptionCatalogEntry(
            game_id=game.id,
            source=source,
            user_id=user_id,
            first_seen_at=run_started_at,
            last_seen_at=run_started_at,
        ))


def sweep_stale_entries(
    db: Session, source: str, run_started_at: datetime, user_id: Optional[int] = None
) -> int:
    """Delete entries this sync run didn't touch — they've left the catalog."""
    query = db.query(SubscriptionCatalogEntry).filter(
        SubscriptionCatalogEntry.source == source,
        SubscriptionCatalogEntry.last_seen_at < run_started_at,
    )
    query = query.filter(
        SubscriptionCatalogEntry.user_id.is_(None) if user_id is None
        else SubscriptionCatalogEntry.user_id == user_id
    )
    return query.delete(synchronize_session=False)
