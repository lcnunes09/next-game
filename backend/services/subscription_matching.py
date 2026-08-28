"""
Shared game-matching for subscription catalog syncs (Game Pass, PS Plus).

Matches an existing Game by normalised name — the same igdb_match.normalise()
already used for Steam/PSN/IGDB joins — or creates a bare row exactly like
xbox_sync.upsert_game / psn_sync.upsert_game already do. IGDB metadata then
arrives for free via the existing hourly enrich_igdb_task, which enriches
any Game with igdb_enriched_at IS NULL regardless of where it came from — no
need for a subscription sync to call IGDB search itself.

A plain case-insensitive exact match was tried first and found to miss most
real matches: Microsoft's own Game Pass catalog titles almost always carry
an edition suffix the user's owned copy never does ("Avowed" is listed as
"Avowed Standard Edition", "Forza Horizon 5" as "Forza Horizon 5 Standard
Edition") — confirmed live against a real account, where only 12 of 24
owned Xbox games matched under exact comparison despite most of the rest
genuinely being on Game Pass. normalise() already strips exactly this noise
("standard edition", "legendary edition", trademark symbols, ...) since it
was built to solve the identical problem for Xbox/PSN → IGDB matching.

This still doesn't bridge every case — "Ryse: Legendary Edition" (Microsoft's
catalog name) has no shared word with "Ryse: Son of Rome" (Xbox's own
library name) once "Legendary Edition" is stripped as noise rather than a
real subtitle, so the two don't collapse to the same key. A same-titled row
that turns out to be a different game is exactly what services/game_merge.py's
conflict guard already exists to catch; sync-time matching doesn't need to
be more precise than Xbox/PSN sync already is.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from models import Game, SubscriptionCatalogEntry
from services.igdb_match import normalise


def build_normalised_index(db: Session) -> dict[str, int]:
    """One-time index of every existing game's normalised name -> id, built
    once per sync run rather than queried per title — the games table is
    small enough (low five figures) for an in-memory pass to be far cheaper
    than a query per catalog title, and it lets find_or_create_game() do a
    dict lookup instead of a per-title SQL query."""
    index: dict[str, int] = {}
    for game_id, name in db.query(Game.id, Game.name).all():
        key = normalise(name)
        if key and key not in index:
            index[key] = game_id
    return index


def find_or_create_game(db: Session, title: str, index: dict[str, int]) -> Game:
    key = normalise(title)
    game_id = index.get(key)
    if game_id is not None:
        return db.get(Game, game_id)
    game = Game(name=title)
    db.add(game)
    db.flush()
    if key:
        index[key] = game.id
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
