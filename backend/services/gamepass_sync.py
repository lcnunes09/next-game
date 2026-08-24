"""
Xbox Game Pass catalog sync.

Confirmed via scripts/subscriptions-spike/gamepass.py: catalog.gamepass.com
and displaycatalog.mp.microsoft.com are both public and unauthenticated — no
Microsoft app registration or OAuth needed, unlike xbox_sync.py's library
sync. This is why the sync is global (one run covers every user), not
per-account.

Matching is deliberately shallow: look for an existing Game by exact
(case-insensitive) name, and if nothing matches, create a bare row exactly
like xbox_sync.upsert_game / psn_sync.upsert_game already do. IGDB metadata
then arrives for free via the existing hourly enrich_igdb_task, which enriches
any Game with igdb_enriched_at IS NULL regardless of where it came from — no
need to call IGDB search here too. A same-titled row that turns out to be a
different game (or an edition variant that should have stayed separate) is
exactly what services/game_merge.py's conflict guard already exists to catch;
sync-time matching doesn't need to be more precise than Xbox/PSN sync already
is.
"""
import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

import subscriptions
from models import Game, SubscriptionCatalogEntry

logger = logging.getLogger(__name__)

MARKET = "US"
LANGUAGE = "en-us"

#: Fixed per catalog, not account-specific. Source: a long-standing Reddit
#: thread (r/XboxGamePass, "public API for fetching the list of Game Pass
#: games"), cross-checked against github.com/NikkelM/Game-Pass-API.
SIGL_IDS = {
    subscriptions.GAMEPASS_CONSOLE: "f6f1f99f-9b49-4ccd-b3bf-4d9767a77f5e",
    subscriptions.GAMEPASS_PC: "fdd9e2a7-0fee-49f6-ad69-4354098401ff",
    subscriptions.GAMEPASS_EA_PLAY: "b8900d09-a491-44cc-916e-32b5acae621b",
}

PRODUCTS_BATCH_SIZE = 200


async def _fetch_catalog_ids(source: str) -> list[str]:
    sigl_id = SIGL_IDS[source]
    url = f"https://catalog.gamepass.com/sigls/v2?id={sigl_id}&language={LANGUAGE}&market={MARKET}"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    # First entry is metadata about the sigl itself, not a game.
    return [entry["id"] for entry in data if "id" in entry]


async def _resolve_titles(ids: list[str]) -> list[str]:
    titles = []
    async with httpx.AsyncClient(timeout=20) as client:
        for start in range(0, len(ids), PRODUCTS_BATCH_SIZE):
            batch = ids[start:start + PRODUCTS_BATCH_SIZE]
            url = (
                "https://displaycatalog.mp.microsoft.com/v7.0/products"
                f"?bigIds={','.join(batch)}&market={MARKET}&languages={LANGUAGE}"
            )
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            for p in data.get("Products", []):
                localized = (p.get("LocalizedProperties") or [{}])[0]
                title = localized.get("ProductTitle")
                if title:
                    titles.append(title)
    return titles


def _find_or_create_game(db: Session, title: str) -> Game:
    game = db.query(Game).filter(func.lower(Game.name) == title.lower()).first()
    if game:
        return game
    game = Game(name=title)
    db.add(game)
    db.flush()
    return game


def _upsert_entry(db: Session, game: Game, source: str, run_started_at: datetime) -> None:
    entry = (
        db.query(SubscriptionCatalogEntry)
        .filter_by(game_id=game.id, source=source)
        .first()
    )
    if entry:
        entry.last_seen_at = run_started_at
    else:
        db.add(SubscriptionCatalogEntry(
            game_id=game.id,
            source=source,
            first_seen_at=run_started_at,
            last_seen_at=run_started_at,
        ))


async def sync_source(db: Session, source: str) -> dict:
    """Sync one Game Pass catalog (console/pc/eaPlay). Idempotent."""
    run_started_at = datetime.now(timezone.utc)

    ids = await _fetch_catalog_ids(source)
    titles = await _resolve_titles(ids)

    # A catalog can list the same title under more than one product id (a
    # bundle and its base game sharing a display name, seen live against the
    # real catalog) — upserting the same (game_id, source) twice in one run
    # hits the unique constraint before the first insert has flushed.
    seen_game_ids: set[int] = set()
    for title in titles:
        game = _find_or_create_game(db, title)
        if game.id in seen_game_ids:
            continue
        seen_game_ids.add(game.id)
        _upsert_entry(db, game, source, run_started_at)
    db.commit()

    removed = (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.source == source,
            SubscriptionCatalogEntry.last_seen_at < run_started_at,
        )
        .delete(synchronize_session=False)
    )
    db.commit()

    logger.info(
        "Game Pass sync (%s): %d titles seen, %d left the catalog", source, len(titles), removed
    )
    return {"source": source, "seen": len(titles), "removed": removed}


async def sync_all(db: Session) -> dict:
    results = {}
    for source in SIGL_IDS:
        results[source] = await sync_source(db, source)
    return results
