"""
Discover catalog ingestion from IGDB.
Fetches top games by rating and upserts into the games table (by igdb_id / steam_appid).
Used to recommend games outside the user's library.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from config import get_settings
from models import Game

logger = logging.getLogger(__name__)

# IGDB rate limit: 4 requests/sec — we throttle between batches
BATCH_SIZE = 500
STEAM_EXTERNAL_CATEGORY = 1  # IGDB external_games category for Steam


def _extract_steam_appid(igdb_game: dict) -> Optional[int]:
    """Get Steam app id from IGDB external_games (category 1 = Steam)."""
    for ext in igdb_game.get("external_games") or []:
        if ext.get("category") == STEAM_EXTERNAL_CATEGORY:
            uid = ext.get("uid")
            if uid is not None:
                try:
                    return int(uid)
                except (TypeError, ValueError):
                    pass
    return None


def _parse_catalog_game(igdb_game: dict) -> dict:
    """Parse IGDB game dict into fields for Game upsert. Reuses same shape as api.igdb.parse_igdb_data."""
    genres = [g["name"] for g in igdb_game.get("genres") or []]
    themes = [t["name"] for t in igdb_game.get("themes") or []]
    game_modes = [m["name"] for m in igdb_game.get("game_modes") or []]
    perspectives = [p["name"] for p in igdb_game.get("player_perspectives") or []]

    developer = None
    publisher = None
    for company in igdb_game.get("involved_companies") or []:
        if company.get("developer") and not developer:
            developer = company.get("company", {}).get("name")
        if company.get("publisher") and not publisher:
            publisher = company.get("company", {}).get("name")

    release_ts = igdb_game.get("first_release_date")
    release_year = None
    if release_ts:
        release_year = datetime.fromtimestamp(release_ts, tz=timezone.utc).year

    return {
        "igdb_id": igdb_game.get("id"),
        "name": igdb_game.get("name") or "Unknown",
        "description": igdb_game.get("summary"),
        "genres": genres,
        "themes": themes,
        "game_modes": game_modes,
        "player_perspectives": perspectives,
        "developer": developer,
        "publisher": publisher,
        "release_year": release_year,
        "igdb_rating": igdb_game.get("rating"),
        "igdb_rating_count": igdb_game.get("rating_count"),
        "igdb_aggregated_rating": igdb_game.get("aggregated_rating"),
        "steam_appid": _extract_steam_appid(igdb_game),
    }


def _upsert_catalog_game(db: Session, parsed: dict) -> Game:
    """
    Upsert a game from the catalog. Prefer match by igdb_id; then by steam_appid if present.
    Avoids duplicating library games: if steam_appid exists and matches an existing game, update that row.
    """
    igdb_id = parsed["igdb_id"]
    steam_appid = parsed.get("steam_appid")

    existing = db.query(Game).filter(Game.igdb_id == igdb_id).first()
    if existing:
        for key, value in parsed.items():
            if key != "steam_appid" or value is not None:
                setattr(existing, key, value)
        existing.igdb_enriched_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(existing)
        return existing

    if steam_appid is not None:
        by_steam = db.query(Game).filter(Game.steam_appid == steam_appid).first()
        if by_steam:
            for key, value in parsed.items():
                setattr(by_steam, key, value)
            by_steam.igdb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(by_steam)
            return by_steam

    game = Game(
        steam_appid=steam_appid,
        igdb_id=igdb_id,
        name=parsed["name"],
        description=parsed.get("description"),
        genres=parsed.get("genres") or [],
        themes=parsed.get("themes") or [],
        game_modes=parsed.get("game_modes") or [],
        player_perspectives=parsed.get("player_perspectives") or [],
        developer=parsed.get("developer"),
        publisher=parsed.get("publisher"),
        release_year=parsed.get("release_year"),
        igdb_rating=parsed.get("igdb_rating"),
        igdb_rating_count=parsed.get("igdb_rating_count"),
        igdb_aggregated_rating=parsed.get("igdb_aggregated_rating"),
        igdb_enriched_at=datetime.now(timezone.utc),
    )
    db.add(game)
    db.commit()
    db.refresh(game)
    return game


async def fetch_catalog_batch(offset: int, limit: int) -> list[dict]:
    """Fetch one batch of games from IGDB (top by rating). Requires api.igdb.igdb_query."""
    from api.igdb import igdb_query

    query = (
        "fields id,name,summary,genres.name,themes.name,game_modes.name,"
        "player_perspectives.name,involved_companies.company.name,involved_companies.developer,"
        "involved_companies.publisher,rating,rating_count,aggregated_rating,first_release_date,"
        "external_games.uid,external_games.category; "
        "where rating != null; "
        "sort rating desc; "
        f"limit {limit}; offset {offset};"
    )
    results = await igdb_query("games", query)
    return results if isinstance(results, list) else []


async def ingest_catalog(db: Session, limit: Optional[int] = None) -> int:
    """
    Fetch top games from IGDB by rating and upsert into games table.
    Idempotent: matches by igdb_id then steam_appid to avoid duplicates.
    Returns number of games processed (upserted or updated).
    """
    settings = get_settings()
    max_games = limit if limit is not None else settings.catalog_size
    total = 0

    offset = 0
    while offset < max_games:
        batch_limit = min(BATCH_SIZE, max_games - offset)
        batch = await fetch_catalog_batch(offset, batch_limit)
        if not batch:
            break

        for igdb_game in batch:
            try:
                parsed = _parse_catalog_game(igdb_game)
                if not parsed.get("igdb_id"):
                    continue
                _upsert_catalog_game(db, parsed)
                total += 1
            except Exception as e:
                logger.warning("Catalog upsert failed for igdb_id %s: %s", igdb_game.get("id"), e)

        offset += len(batch)
        if len(batch) < batch_limit:
            break

        # Throttle: IGDB allows 4 req/s
        import asyncio
        await asyncio.sleep(0.3)

    logger.info("Catalog ingestion finished: %d games processed (limit=%d)", total, max_games)
    return total
