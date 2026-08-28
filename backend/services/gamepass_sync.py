"""
Xbox Game Pass catalog sync.

Confirmed via scripts/subscriptions-spike/gamepass.py: catalog.gamepass.com
and displaycatalog.mp.microsoft.com are both public and unauthenticated — no
Microsoft app registration or OAuth needed, unlike xbox_sync.py's library
sync. This is why the sync is global (one run covers every user), not
per-account.

Matching (find-or-create by name) is shared with ps_plus_sync.py — see
services/subscription_matching.py for why it stays deliberately shallow.
"""
import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

import subscriptions
from services.subscription_matching import build_normalised_index, find_or_create_game, sweep_stale_entries, upsert_entry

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


async def sync_source(db: Session, source: str, index: dict[str, int] | None = None) -> dict:
    """Sync one Game Pass catalog (console/pc/eaPlay). Idempotent.

    index is the normalised-name lookup from build_normalised_index() —
    accepted as a param (not built here) so sync_all() can build it once and
    share it across all three catalogs instead of re-scanning the games
    table per source."""
    run_started_at = datetime.now(timezone.utc)
    if index is None:
        index = build_normalised_index(db)

    ids = await _fetch_catalog_ids(source)
    titles = await _resolve_titles(ids)

    # A catalog can list the same title under more than one product id (a
    # bundle and its base game sharing a display name, seen live against the
    # real catalog) — upserting the same (game_id, source) twice in one run
    # hits the unique constraint before the first insert has flushed.
    seen_game_ids: set[int] = set()
    for title in titles:
        game = find_or_create_game(db, title, index)
        if game.id in seen_game_ids:
            continue
        seen_game_ids.add(game.id)
        upsert_entry(db, game, source, run_started_at)
    db.commit()

    removed = sweep_stale_entries(db, source, run_started_at)
    db.commit()

    logger.info(
        "Game Pass sync (%s): %d titles seen, %d left the catalog", source, len(titles), removed
    )
    return {"source": source, "seen": len(titles), "removed": removed}


async def sync_all(db: Session) -> dict:
    index = build_normalised_index(db)
    results = {}
    for source in SIGL_IDS:
        results[source] = await sync_source(db, source, index)
    return results
