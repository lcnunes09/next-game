"""
Discover catalog ingestion from IGDB.
Fetches top games by rating and upserts into the games table (by igdb_id / steam_appid).
Used to recommend games outside the user's library.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy import func, select

from config import get_settings
from models import Game
from services.igdb_match import artwork_fields, cover_image_url

logger = logging.getLogger(__name__)

# IGDB rate limit: 4 requests/sec — enforced by services.rate_limiter at the
# igdb_query() chokepoint itself, shared with every other IGDB caller in the
# app, so batches here no longer need their own inter-batch delay.
BATCH_SIZE = 500
#: IGDB's `external_games.category` field is deprecated and no longer
#: populated on any row — confirmed directly against the live API (every
#: external_games entry for real games came back with `category` entirely
#: absent). `external_game_source` is the current field IGDB actually fills
#: in; its id 1 for Steam is confirmed via the `external_game_sources`
#: lookup endpoint. Using the dead field meant this exact-match lookup
#: silently never matched anything, for any game, and every Steam-linked
#: title fell back to fuzzy name matching instead — which is how "Stray"
#: ended up matched to the unrelated "Stray Cat".
STEAM_EXTERNAL_GAME_SOURCE = 1  # IGDB external_game_source id for Steam

# New-releases lane: two decoupled windows, not one. The ingest window is a
# buffer (late/corrected IGDB metadata, slow accumulation of follows/hypes
# shouldn't starve the lane); the lane/display window (applied separately, at
# read time, in recommender/hybrid.py) is the actual "is this still new"
# bar — a June release isn't new in September even though it's still sitting
# in the ingest buffer.
NEW_RELEASE_INGEST_WINDOW_DAYS = 120
NEW_RELEASE_LANE_WINDOW_DAYS = 30
# Hard cap per ingest run. Without the rating_count>=10 floor the normal
# catalog query relies on, this is the backstop against a run pulling in
# thousands of asset-flip/shovelware rows on days with a lot of worldwide
# releases.
NEW_RELEASE_INGEST_CAP = 400
# PC, PS4, PS5, Xbox One, Xbox Series X|S — IGDB platform ids. This app has
# no Nintendo Switch support at all (see platforms.py), so Switch releases
# are deliberately excluded rather than surfaced with nowhere to display
# platform-specific ownership.
NEW_RELEASE_PLATFORM_IDS = (6, 48, 49, 167, 169)

# Upcoming-releases lane ("Coming Soon"): the same decoupled-window pattern
# as New Releases above, mirrored forward instead of back. Ingest window is
# a wide buffer (an announced title's date can move as it firms up); the
# lane/display window (applied at read time, in recommender/hybrid.py) is
# the "worth telling the user about now" bar — a title 5 months out is
# announced but not yet actionable.
UPCOMING_RELEASE_INGEST_WINDOW_DAYS = 180
UPCOMING_LANE_WINDOW_DAYS = 90
# Same backstop reasoning as NEW_RELEASE_INGEST_CAP — no rating floor to
# rely on here either.
UPCOMING_RELEASE_INGEST_CAP = 400


def _extract_steam_appid(igdb_game: dict) -> Optional[int]:
    """Get Steam app id from IGDB external_games (external_game_source 1 = Steam)."""
    for ext in igdb_game.get("external_games") or []:
        if ext.get("external_game_source") == STEAM_EXTERNAL_GAME_SOURCE:
            uid = ext.get("uid")
            if uid is not None:
                try:
                    return int(uid)
                except (TypeError, ValueError):
                    pass
    return None


def _parse_catalog_game(igdb_game: dict) -> dict:
    """Parse IGDB game dict into fields for Game upsert."""
    genres = [g["name"] for g in igdb_game.get("genres") or []]
    themes = [t["name"] for t in igdb_game.get("themes") or []]
    game_modes = [m["name"] for m in igdb_game.get("game_modes") or []]
    perspectives = [p["name"] for p in igdb_game.get("player_perspectives") or []]
    platform_names = [p["name"] for p in igdb_game.get("platforms") or []]

    developer = None
    publisher = None
    for company in igdb_game.get("involved_companies") or []:
        if company.get("developer") and not developer:
            developer = company.get("company", {}).get("name")
        if company.get("publisher") and not publisher:
            publisher = company.get("company", {}).get("name")

    release_ts = igdb_game.get("first_release_date")
    release_year = None
    first_release_date = None
    if release_ts:
        first_release_date = datetime.fromtimestamp(release_ts, tz=timezone.utc)
        release_year = first_release_date.year

    # Extract age ratings (to filter adult content)
    age_ratings = []
    for rating in igdb_game.get("age_ratings") or []:
        if isinstance(rating, dict) and rating.get("rating"):
            age_ratings.append(rating["rating"])
        elif isinstance(rating, int):
            age_ratings.append(rating)
    
    return {
        "igdb_id": igdb_game.get("id"),
        "name": igdb_game.get("name") or "Unknown",
        "description": igdb_game.get("summary"),
        "genres": genres,
        "themes": themes,
        "game_modes": game_modes,
        "player_perspectives": perspectives,
        "igdb_platforms": platform_names,
        "developer": developer,
        "publisher": publisher,
        "release_year": release_year,
        "first_release_date": first_release_date,
        "igdb_rating": igdb_game.get("rating"),
        "igdb_rating_count": igdb_game.get("rating_count"),
        "igdb_aggregated_rating": igdb_game.get("aggregated_rating"),
        "igdb_status": igdb_game.get("status"),
        "steam_appid": _extract_steam_appid(igdb_game),
        # IGDB's portrait cover — its own field (igdb_cover_url), never
        # header_image. See the matching note in api/igdb.py's
        # parse_igdb_data for why: header_image is filled only by a
        # genuinely landscape source (Steam sync), never by IGDB's portrait
        # cover art — that's what GameCard's portrait grid needs this
        # separate field for.
        "igdb_cover_url": cover_image_url(igdb_game.get("cover")),
        **artwork_fields(igdb_game.get("artworks")),
        "category": igdb_game.get("category"),
        "age_ratings": age_ratings if age_ratings else None,
        "igdb_version_parent": igdb_game.get("version_parent"),
        # dlcs/expansions combined into one "does DLC-shaped content exist
        # for this game" column — see 0057_game_igdb_dlc_ids.py.
        "igdb_dlc_ids": (igdb_game.get("dlcs") or []) + (igdb_game.get("expansions") or []) or None,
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
        igdb_cover_url=parsed.get("igdb_cover_url"),
        igdb_artwork_url=parsed.get("igdb_artwork_url"),
        igdb_artwork_width=parsed.get("igdb_artwork_width"),
        igdb_artwork_height=parsed.get("igdb_artwork_height"),
        igdb_artwork_candidates=parsed.get("igdb_artwork_candidates"),
        genres=parsed.get("genres") or [],
        themes=parsed.get("themes") or [],
        game_modes=parsed.get("game_modes") or [],
        player_perspectives=parsed.get("player_perspectives") or [],
        igdb_platforms=parsed.get("igdb_platforms") or [],
        developer=parsed.get("developer"),
        publisher=parsed.get("publisher"),
        release_year=parsed.get("release_year"),
        first_release_date=parsed.get("first_release_date"),
        igdb_rating=parsed.get("igdb_rating"),
        igdb_rating_count=parsed.get("igdb_rating_count"),
        igdb_aggregated_rating=parsed.get("igdb_aggregated_rating"),
        igdb_status=parsed.get("igdb_status"),
        category=parsed.get("category"),
        age_ratings=parsed.get("age_ratings"),
        igdb_version_parent=parsed.get("igdb_version_parent"),
        igdb_dlc_ids=parsed.get("igdb_dlc_ids"),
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
        "fields id,name,summary,cover.url,artworks.url,artworks.width,artworks.height,genres.name,themes.name,game_modes.name,platforms.name,"
        "player_perspectives.name,involved_companies.company.name,involved_companies.developer,"
        "involved_companies.publisher,rating,rating_count,aggregated_rating,first_release_date,"
        "external_games.uid,external_games.external_game_source,category,age_ratings.rating,version_parent,dlcs,expansions; "
        # rating_count >= 10 (matching the existing, if unused, standard
        # _fetch_master_batch already applies below): sorting by `rating
        # desc` alone let a handful of high-rating/low-vote outliers
        # (e.g. a 98/100 from 2 ratings) crowd out broadly-validated
        # games in the discover pool, ahead of titles with a real,
        # meaningfully-sized rating behind them.
        "where rating != null & rating_count >= 10 & cover != null & category = 0 & themes != (42); "
        "sort rating desc; "
        f"limit {limit}; offset {offset};"
    )
    results = await igdb_query("games", query)
    return results if isinstance(results, list) else []


async def fetch_new_releases_batch(offset: int, limit: int, now: Optional[datetime] = None) -> list[dict]:
    """
    Fetch one batch of recently released games from IGDB, bypassing the
    rating_count floor fetch_catalog_batch relies on (a brand-new release
    can't have accumulated 10 ratings yet). Bounded both below (the ingest
    window) and above (now) — an unbounded `sort first_release_date desc`
    would return unreleased, announced-future titles first, since IGDB
    tracks those too.

    With no rating-based quality signal available, `genres != null` +
    the platform filter + sorting by `follows desc` (not chronologically)
    stand in as the anti-shovelware gate: follows/hypes don't need any
    accumulated post-launch ratings, but still separate a real release
    from asset-flip/mobile-port noise the way pure recency can't.

    No `category = 0` filter — `category` is null for nearly every
    just-submitted entry in real IGDB data (freshly
    listed titles haven't been classified yet), so requiring it here would
    filter out almost the entire pool this function exists to reach. Same
    precedent _fetch_master_batch already established for this exact
    reason: DLC/expansion cleanup happens downstream in
    _cleanup_unwanted_games instead, once category eventually populates.
    """
    from api.igdb import igdb_query

    reference = now or datetime.now(timezone.utc)
    lower_bound = int((reference - timedelta(days=NEW_RELEASE_INGEST_WINDOW_DAYS)).timestamp())
    upper_bound = int(reference.timestamp())
    platform_ids = ",".join(str(p) for p in NEW_RELEASE_PLATFORM_IDS)

    query = (
        "fields id,name,summary,cover.url,artworks.url,artworks.width,artworks.height,genres.name,themes.name,game_modes.name,platforms.name,"
        "player_perspectives.name,involved_companies.company.name,involved_companies.developer,"
        "involved_companies.publisher,rating,rating_count,aggregated_rating,first_release_date,status,"
        "external_games.uid,external_games.external_game_source,category,age_ratings.rating,version_parent,dlcs,expansions; "
        f"where first_release_date >= {lower_bound} & first_release_date <= {upper_bound} & "
        f"platforms = ({platform_ids}) & genres != null & cover != null & themes != (42); "
        "sort follows desc; "
        f"limit {limit}; offset {offset};"
    )
    results = await igdb_query("games", query)
    return results if isinstance(results, list) else []


async def ingest_new_releases(db: Session, now: Optional[datetime] = None, limit: Optional[int] = None) -> int:
    """
    Fetch and upsert recently released games IGDB has follows/hypes signal
    for, despite them never clearing the normal catalog ingest's rating
    floor. Returns number of games processed (upserted or updated).
    """
    max_games = limit if limit is not None else NEW_RELEASE_INGEST_CAP
    total = 0

    offset = 0
    while offset < max_games:
        batch_limit = min(BATCH_SIZE, max_games - offset)
        batch = await fetch_new_releases_batch(offset, batch_limit, now=now)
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
                logger.warning("New-releases upsert failed for igdb_id %s: %s", igdb_game.get("id"), e)

        offset += len(batch)
        if len(batch) < batch_limit:
            break

    logger.info("New-releases ingestion finished: %d games processed (limit=%d)", total, max_games)
    return total


async def fetch_upcoming_releases_batch(offset: int, limit: int, now: Optional[datetime] = None) -> list[dict]:
    """
    Fetch one batch of not-yet-released games from IGDB — the mirror image
    of fetch_new_releases_batch, bounded forward instead of back:
    first_release_date > now (must not already be out) and <=
    now + UPCOMING_RELEASE_INGEST_WINDOW_DAYS (an ingest buffer, not the
    lane's own tighter display window — see UPCOMING_LANE_WINDOW_DAYS,
    applied separately at read time).

    Same anti-shovelware gate as new-releases: no rating signal exists yet
    for an unreleased title, so genres != null + the platform filter +
    sorting by follows desc stand in. No category = 0 filter either, same
    reason — IGDB leaves category null for most freshly-listed entries.

    Does NOT require igdb_status to be set (a future date is a far harder
    signal to get backwards than a past one — see
    get_new_releases_candidate_game_ids's own status guard for the case
    that direction actually needed fixing), but status IS fetched so
    get_upcoming_releases_candidate_game_ids can exclude a row IGDB itself
    says is cancelled/delisted even if a stale future date is still sitting
    on it.
    """
    from api.igdb import igdb_query

    reference = now or datetime.now(timezone.utc)
    lower_bound = int(reference.timestamp())
    upper_bound = int((reference + timedelta(days=UPCOMING_RELEASE_INGEST_WINDOW_DAYS)).timestamp())
    platform_ids = ",".join(str(p) for p in NEW_RELEASE_PLATFORM_IDS)

    query = (
        "fields id,name,summary,cover.url,artworks.url,artworks.width,artworks.height,genres.name,themes.name,game_modes.name,platforms.name,"
        "player_perspectives.name,involved_companies.company.name,involved_companies.developer,"
        "involved_companies.publisher,rating,rating_count,aggregated_rating,first_release_date,status,"
        "external_games.uid,external_games.external_game_source,category,age_ratings.rating,version_parent,dlcs,expansions; "
        f"where first_release_date > {lower_bound} & first_release_date <= {upper_bound} & "
        f"platforms = ({platform_ids}) & genres != null & cover != null & themes != (42); "
        "sort follows desc; "
        f"limit {limit}; offset {offset};"
    )
    results = await igdb_query("games", query)
    return results if isinstance(results, list) else []


async def ingest_upcoming_releases(db: Session, now: Optional[datetime] = None, limit: Optional[int] = None) -> int:
    """
    Fetch and upsert not-yet-released games matching the Coming Soon lane's
    ingest window. Mirrors ingest_new_releases exactly. Returns number of
    games processed (upserted or updated).
    """
    max_games = limit if limit is not None else UPCOMING_RELEASE_INGEST_CAP
    total = 0

    offset = 0
    while offset < max_games:
        batch_limit = min(BATCH_SIZE, max_games - offset)
        batch = await fetch_upcoming_releases_batch(offset, batch_limit, now=now)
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
                logger.warning("Upcoming-releases upsert failed for igdb_id %s: %s", igdb_game.get("id"), e)

        offset += len(batch)
        if len(batch) < batch_limit:
            break

    logger.info("Upcoming-releases ingestion finished: %d games processed (limit=%d)", total, max_games)
    return total


def _cleanup_unwanted_games(db: Session) -> int:
    """
    Delete DLC, expansions, and adult content from the *catalog*.
    Returns number of games deleted.

    Games in someone's library are never touched. They are owned data, not
    catalog filler: a Steam import starts with no genres until IGDB enrichment
    runs, so the "insufficient metadata" rule below would otherwise delete a
    freshly synced library — and its user_games rows with it.
    """
    from models import UserGame, Recommendation

    # Fetch catalog games and filter in Python (SQLite doesn't support array_length)
    owned_game_ids = select(UserGame.game_id).distinct()
    all_games = db.query(Game).filter(~Game.id.in_(owned_game_ids)).all()

    unwanted_ids = []
    for g in all_games:
        # DLC/expansions (category != 0)
        if g.category is not None and g.category != 0:
            unwanted_ids.append(g.id)
            continue
        
        # Adult content (Erotic theme)
        if g.themes and "Erotic" in g.themes:
            unwanted_ids.append(g.id)
            continue
        
        # Insufficient metadata (no genres)
        if not g.genres or len(g.genres) == 0:
            unwanted_ids.append(g.id)
            continue
    
    if not unwanted_ids:
        return 0
    
    # Delete associated records first
    db.query(UserGame).filter(UserGame.game_id.in_(unwanted_ids)).delete(synchronize_session=False)
    db.query(Recommendation).filter(Recommendation.game_id.in_(unwanted_ids)).delete(synchronize_session=False)
    
    # Delete the games
    deleted = db.query(Game).filter(Game.id.in_(unwanted_ids)).delete(synchronize_session=False)
    db.commit()
    
    logger.info("Cleaned up %d unwanted games (DLC, adult content, or insufficient metadata)", deleted)
    return deleted


async def ingest_catalog(db: Session, limit: Optional[int] = None) -> int:
    """
    Fetch top games from IGDB by rating and upsert into games table.
    Idempotent: matches by igdb_id then steam_appid to avoid duplicates.
    Returns number of games processed (upserted or updated).
    
    First cleans up any DLC, adult content, or games with insufficient metadata.
    """
    # Clean up unwanted games before ingesting new ones
    _cleanup_unwanted_games(db)
    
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

    logger.info("Catalog ingestion finished: %d games processed (limit=%d)", total, max_games)
    return total


MASTER_DB_PROGRESS_KEY = "master_db_progress"
MASTER_DB_LAST_BATCH_KEY = "master_db_last_batch"
MASTER_DB_CANCELLED_KEY = "master_db_cancelled"
MASTER_DB_AUTO_RESUME_LOCK_KEY = "master_db_auto_resume_lock"
MASTER_DB_COMPLETE_THRESHOLD = 5000
MASTER_DB_PROGRESS_TTL = 7200  # 2 hours (refreshed per batch; expires if worker crashes)
MASTER_DB_LAST_BATCH_TTL = 7 * 86400  # 7 days
MASTER_DB_COMPLETE_TTL = 30 * 86400  # 30 days
MASTER_DB_HELD_BACK_TTL = 86400  # 24 hours
MASTER_DB_CANCELLED_TTL = 86400  # 24 hours


def _decode_redis_str(raw) -> str:
    if raw is None:
        return ""
    return raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)


def _is_in_progress_value(progress_str: str) -> bool:
    parts = progress_str.split(":")
    if len(parts) != 3:
        return False
    try:
        int(parts[0])
        int(parts[1])
        int(parts[2])
        return True
    except ValueError:
        return False


def should_auto_resume_master_db(db: Session, redis_client, settings) -> tuple[bool, str]:
    """Return (True, "ok") only when resuming Master DB ingestion is safe."""
    from services import call_policy

    if not settings.igdb_client_id or not settings.igdb_client_secret:
        return False, "igdb_unconfigured"
    if redis_client is None:
        return False, "redis_unavailable"

    progress_str = _decode_redis_str(redis_client.get(MASTER_DB_PROGRESS_KEY))
    if progress_str == "complete":
        return False, "already_complete"
    if _is_in_progress_value(progress_str):
        return False, "already_running"
    if redis_client.get(MASTER_DB_CANCELLED_KEY):
        return False, "cancelled"

    has_last_batch = bool(redis_client.get(MASTER_DB_LAST_BATCH_KEY))
    needs_retry = progress_str in ("held_back", "failed")
    total_games = db.query(Game).count()
    if not (has_last_batch or needs_retry or total_games < MASTER_DB_COMPLETE_THRESHOLD):
        return False, "threshold_met"

    if call_policy.paused_until(settings.redis_url, "igdb") is not None:
        return False, "igdb_paused"
    if call_policy.breaker_until(settings.redis_url, "igdb") is not None:
        return False, "igdb_breaker_open"

    day_cap = call_policy.limits_for("igdb").day_cap
    today = call_policy.calls_today(settings.redis_url, "igdb")
    if today is None:
        return False, "igdb_usage_unknown"
    if today >= int(call_policy.SLOWED_SHARE * day_cap):
        return False, "igdb_budget_high"

    return True, "ok"


async def ingest_master_database(db: Session, redis_client) -> int:
    """
    Ingest master game database from IGDB with quality filters.
    Target: ~5,500 high-quality games from all platforms.
    
    Quality filters:
    - rating != null & cover != null (must have rating and cover)
    - themes != (42) (no erotic/adult content)
    - rating >= 60 (quality threshold)
    - rating_count >= 10 (meaningful sample)
    
    Note: IGDB returns ~5,500 games matching these filters (tested up to offset 10,000)
    
    Progress tracking in Redis (DB 0, shared with the API):
    - master_db_progress: "batch:total:count" or "complete" or "idle" or "failed" or "held_back"
    - master_db_last_batch: last completed batch number
    - master_db_cancelled: set when the user explicitly cancels
    
    Resumable: checks Redis for last completed batch and continues from there.
    """
    TOTAL_GAMES = 10000  # Fetch up to 10k, but expect ~5.5k based on IGDB availability
    BATCH_SIZE = 500
    TOTAL_BATCHES = TOTAL_GAMES // BATCH_SIZE  # 20 batches
    
    # Check for existing progress
    progress_raw = redis_client.get(MASTER_DB_PROGRESS_KEY)
    last_batch_raw = redis_client.get(MASTER_DB_LAST_BATCH_KEY)
    
    start_batch = 0
    total_ingested = 0
    
    if _decode_redis_str(progress_raw) == "complete":
        logger.info("Master database ingestion already complete")
        return 0
    
    if last_batch_raw:
        try:
            start_batch = int(_decode_redis_str(last_batch_raw)) + 1
            logger.info("Resuming master database ingestion from batch %d", start_batch)
        except (ValueError, AttributeError):
            start_batch = 0
    
    # Clean up unwanted games before starting
    if start_batch == 0:
        _cleanup_unwanted_games(db)
    
    # Process batches
    for batch_num in range(start_batch, TOTAL_BATCHES):
        if redis_client.get(MASTER_DB_CANCELLED_KEY):
            redis_client.setex(MASTER_DB_PROGRESS_KEY, MASTER_DB_PROGRESS_TTL, "idle")
            logger.info("Master database ingestion cancelled before batch %d", batch_num + 1)
            return total_ingested

        offset = batch_num * BATCH_SIZE
        
        # Update progress: current_batch:total_batches:games_ingested
        redis_client.setex(
            MASTER_DB_PROGRESS_KEY,
            MASTER_DB_PROGRESS_TTL,
            f"{batch_num}:{TOTAL_BATCHES}:{total_ingested}"
        )
        
        # Fetch batch from IGDB with quality filters
        batch = await _fetch_master_batch(offset, BATCH_SIZE)
        if not batch:
            logger.warning("Empty batch at offset %d, stopping", offset)
            break
        
        # Upsert games
        batch_count = 0
        for igdb_game in batch:
            try:
                parsed = _parse_catalog_game(igdb_game)
                if not parsed.get("igdb_id"):
                    continue
                
                # Skip if already exists (by igdb_id)
                existing = db.query(Game).filter(Game.igdb_id == parsed["igdb_id"]).first()
                if existing:
                    continue
                
                _upsert_catalog_game(db, parsed)
                batch_count += 1
                total_ingested += 1
            except Exception as e:
                logger.warning("Master DB upsert failed for igdb_id %s: %s", igdb_game.get("id"), e)
        
        # Mark batch complete
        redis_client.setex(MASTER_DB_LAST_BATCH_KEY, MASTER_DB_LAST_BATCH_TTL, str(batch_num))
        
        logger.info(
            "Master DB batch %d/%d complete: %d games added (total: %d)",
            batch_num + 1, TOTAL_BATCHES, batch_count, total_ingested
        )

    # Mark complete
    redis_client.setex(MASTER_DB_PROGRESS_KEY, MASTER_DB_COMPLETE_TTL, "complete")
    redis_client.delete(MASTER_DB_LAST_BATCH_KEY)
    redis_client.delete(MASTER_DB_CANCELLED_KEY)
    
    logger.info("Master database ingestion complete: %d games ingested", total_ingested)
    return total_ingested


async def _fetch_master_batch(offset: int, limit: int) -> list[dict]:
    """
    Fetch one batch of games from IGDB for master database.
    Applies strict quality filters.
    """
    from api.igdb import igdb_query
    
    query = (
        "fields id,name,summary,cover.url,artworks.url,artworks.width,artworks.height,genres.name,themes.name,game_modes.name,"
        "platforms.name,player_perspectives.name,involved_companies.company.name,"
        "involved_companies.developer,involved_companies.publisher,"
        "rating,rating_count,aggregated_rating,first_release_date,"
        "external_games.uid,external_games.external_game_source,category,age_ratings.rating,version_parent,dlcs,expansions; "
        "where "
        "rating != null & "                        # Must have rating
        "cover != null & "                         # Must have cover image
        "themes != (42) & "                        # No Erotic content
        "rating >= 60 & "                          # Quality threshold
        "rating_count >= 10; "                     # Meaningful sample
        "sort rating desc; "
        f"limit {limit}; offset {offset};"
    )
    
    # Note: category filter removed because IGDB doesn't populate it for most games
    # DLC filtering will be done in _cleanup_unwanted_games() using other heuristics

    results = await igdb_query("games", query)
    return results if isinstance(results, list) else []


async def backfill_version_parent(db: Session, game_ids: Optional[list[int]] = None) -> int:
    """
    One-time targeted backfill: fetch IGDB's `version_parent` for games that
    were IGDB-enriched before this app's queries requested that field (see
    0046_game_igdb_version_parent). A scoped re-fetch, not a full
    re-enrichment — asks IGDB for only `id, version_parent` per batch,
    through the same rate-limited `igdb_query` chokepoint every other IGDB
    caller uses.

    Pass `game_ids` to backfill exactly those rows (e.g. one user's owned
    library, the only case that matters for keeping sibling editions out of
    that user's discover pool); omit to backfill every IGDB-matched row.
    """
    from api.igdb import igdb_query

    query = db.query(Game).filter(Game.igdb_id.isnot(None), Game.igdb_enriched_at.isnot(None))
    if game_ids is not None:
        query = query.filter(Game.id.in_(game_ids))
    games = query.all()
    if not games:
        return 0

    by_igdb_id = {g.igdb_id: g for g in games}
    igdb_ids = list(by_igdb_id.keys())

    updated = 0
    for i in range(0, len(igdb_ids), BATCH_SIZE):
        chunk = igdb_ids[i:i + BATCH_SIZE]
        ids_str = ",".join(str(x) for x in chunk)
        results = await igdb_query(
            "games",
            f"fields id,version_parent; where id = ({ids_str}); limit {BATCH_SIZE};",
        )
        for row in results or []:
            game = by_igdb_id.get(row.get("id"))
            version_parent = row.get("version_parent")
            if game is not None and game.igdb_version_parent != version_parent:
                game.igdb_version_parent = version_parent
                updated += 1

    db.commit()
    logger.info("IGDB version_parent backfill: %d/%d games updated", updated, len(games))
    return updated


async def backfill_cover_url(db: Session, game_ids: Optional[list[int]] = None) -> int:
    """
    One-time targeted backfill: fetch IGDB's portrait `cover` for
    IGDB-matched games missing igdb_cover_url (see 0063_game_igdb_cover_url
    — the field didn't exist before, so no amount of past enrichment
    populated it). Same shape as backfill_version_parent above — a scoped
    re-fetch of just `id, cover.url` per batch, through the same
    rate-limited igdb_query chokepoint, not a full re-enrichment.

    Real urgency behind this one, not routine: GameCard's portrait grid
    (Library/Catalog) relied on header_image as its portrait fallback for
    a non-Steam game until a separate fix (see igdb_cover_url's own model
    comment) correctly stopped that — leaving every affected row with no
    image at all until this backfill runs.
    """
    from api.igdb import igdb_query

    query = db.query(Game).filter(
        Game.igdb_id.isnot(None), Game.igdb_enriched_at.isnot(None), Game.igdb_cover_url.is_(None)
    )
    if game_ids is not None:
        query = query.filter(Game.id.in_(game_ids))
    games = query.all()
    if not games:
        return 0

    by_igdb_id = {g.igdb_id: g for g in games}
    igdb_ids = list(by_igdb_id.keys())

    updated = 0
    for i in range(0, len(igdb_ids), BATCH_SIZE):
        chunk = igdb_ids[i:i + BATCH_SIZE]
        ids_str = ",".join(str(x) for x in chunk)
        results = await igdb_query(
            "games",
            f"fields id,cover.url; where id = ({ids_str}); limit {BATCH_SIZE};",
        )
        for row in results or []:
            game = by_igdb_id.get(row.get("id"))
            cover_url = cover_image_url(row.get("cover"))
            if game is not None and cover_url is not None:
                game.igdb_cover_url = cover_url
                updated += 1

    db.commit()
    logger.info("IGDB cover_url backfill: %d/%d games updated", updated, len(games))
    return updated


async def backfill_artwork_url(db: Session, game_ids: Optional[list[int]] = None) -> int:
    """
    One-time targeted backfill: re-run select_artwork_candidates against
    already-enriched games that ended up with no igdb_artwork_url. Same
    shape as backfill_cover_url above.

    Real cause behind this one: services.igdb_match.select_artwork_candidates
    used to reject any candidate below a fixed metadata-width floor —
    a real bug, not a fix (IGDB's reported artworks.width/height do not
    reliably match what the t_1080p CDN transform actually serves, e.g.
    "Code Vein II: Mask of Idris" reports 1120x740 but serves a genuinely
    sharp 1635x1080), since fixed to only filter on aspect ratio.
    Every game this floor wrongly emptied stays igdb_artwork_url=None
    until either its next natural re-enrichment or this backfill runs —
    the fix alone doesn't retroactively repair rows it already touched.
    """
    from api.igdb import igdb_query

    query = db.query(Game).filter(
        Game.igdb_id.isnot(None), Game.igdb_enriched_at.isnot(None), Game.igdb_artwork_url.is_(None)
    )
    if game_ids is not None:
        query = query.filter(Game.id.in_(game_ids))
    games = query.all()
    if not games:
        return 0

    by_igdb_id = {g.igdb_id: g for g in games}
    igdb_ids = list(by_igdb_id.keys())

    updated = 0
    for i in range(0, len(igdb_ids), BATCH_SIZE):
        chunk = igdb_ids[i:i + BATCH_SIZE]
        ids_str = ",".join(str(x) for x in chunk)
        results = await igdb_query(
            "games",
            f"fields id,artworks.url,artworks.width,artworks.height; where id = ({ids_str}); limit {BATCH_SIZE};",
        )
        for row in results or []:
            game = by_igdb_id.get(row.get("id"))
            fields = artwork_fields(row.get("artworks"))
            if game is not None and fields["igdb_artwork_url"] is not None:
                game.igdb_artwork_url = fields["igdb_artwork_url"]
                game.igdb_artwork_width = fields["igdb_artwork_width"]
                game.igdb_artwork_height = fields["igdb_artwork_height"]
                game.igdb_artwork_candidates = fields["igdb_artwork_candidates"]
                updated += 1

    db.commit()
    logger.info("IGDB artwork_url backfill: %d/%d games updated", updated, len(games))
    return updated


async def backfill_platforms(db: Session, game_ids: Optional[list[int]] = None) -> int:
    """
    One-time targeted backfill: fetch IGDB's `platforms.name` for
    IGDB-matched games with no igdb_platforms yet (the field didn't exist
    on any past enrichment/ingest call, so no prior run ever populated it —
    see 0065_game_igdb_platforms). Same shape as backfill_cover_url/
    backfill_artwork_url above — a scoped re-fetch of just `id,
    platforms.name` per batch, through the same rate-limited igdb_query
    chokepoint, not a full re-enrichment.
    """
    from api.igdb import igdb_query

    query = db.query(Game).filter(
        Game.igdb_id.isnot(None), Game.igdb_enriched_at.isnot(None), Game.igdb_platforms.is_(None)
    )
    if game_ids is not None:
        query = query.filter(Game.id.in_(game_ids))
    games = query.all()
    if not games:
        return 0

    by_igdb_id = {g.igdb_id: g for g in games}
    igdb_ids = list(by_igdb_id.keys())

    updated = 0
    for i in range(0, len(igdb_ids), BATCH_SIZE):
        chunk = igdb_ids[i:i + BATCH_SIZE]
        ids_str = ",".join(str(x) for x in chunk)
        results = await igdb_query(
            "games",
            f"fields id,platforms.name; where id = ({ids_str}); limit {BATCH_SIZE};",
        )
        for row in results or []:
            game = by_igdb_id.get(row.get("id"))
            platform_names = [p["name"] for p in row.get("platforms") or []]
            if game is not None:
                game.igdb_platforms = platform_names
                updated += 1

    db.commit()
    logger.info("IGDB platforms backfill: %d/%d games updated", updated, len(games))
    return updated
