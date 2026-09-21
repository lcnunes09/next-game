"""
Steam Web API client.
Pure-Python helpers for fetching Steam data and upserting it into the DB.

Steam API rate limits are not publicly documented but community experience
puts the practical limit at ~200 requests / 5 minutes per API key.
We mitigate this by:
  - Fetching achievements for every owned game (Steam often reports playtime_forever=0
    while achievements still exist — e.g. offline or sync lag).
  - Inserting a 150 ms pause every 10 achievement calls.
  - Retrying 429 a few times; on persistent failure returning None so callers
    do not overwrite existing achievement stats with zeros.
"""
import asyncio
import logging
import httpx
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from typing import Optional

from models import User, Game, GamePlatformRef, UserGame
import platforms
from services import completion_capture, sync_state
from services.library_rollup import compute_auto_status, recompute, upsert_source
from config import get_settings

settings = get_settings()
logger = logging.getLogger(__name__)

STEAM_API_BASE = "https://api.steampowered.com"


def _achievement_is_unlocked(ach: dict) -> bool:
    """Steam may use achieved=0/1, booleans, or strings depending on app/API."""
    v = ach.get("achieved")
    if v is True:
        return True
    if v in (1, 1.0):
        return True
    if isinstance(v, str) and v.strip().lower() in ("1", "true"):
        return True
    return False


async def fetch_owned_games(steam_id: str) -> list[dict]:
    """
    Fetch owned games from Steam API.
    
    Note: Steam's GetOwnedGames API has a known bug where some games
    (especially newer titles) are not returned even though the user owns them.
    We supplement this with GetRecentlyPlayedGames to catch missing games.
    """
    # Get owned games (primary source)
    url = f"{STEAM_API_BASE}/IPlayerService/GetOwnedGames/v0001/"
    params = {
        "key": settings.steam_api_key,
        "steamid": steam_id,
        "include_appinfo": 1,
        "include_played_free_games": 1,
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    owned_games = data.get("response", {}).get("games", [])
    
    # Get recently played games (catches games missing from GetOwnedGames)
    recent_url = f"{STEAM_API_BASE}/IPlayerService/GetRecentlyPlayedGames/v0001/"
    recent_params = {
        "key": settings.steam_api_key,
        "steamid": steam_id,
        "count": 50,  # Get up to 50 recent games
        "format": "json",
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(recent_url, params=recent_params)
            resp.raise_for_status()
            data = resp.json()
        recent_games = data.get("response", {}).get("games", [])
        
        # Merge recent games into owned games (avoid duplicates)
        # Note: GetRecentlyPlayedGames doesn't include rtime_last_played,
        # but we can infer these were played recently. Mark with a flag
        # so sync logic can set last_played to current time.
        owned_appids = {g["appid"] for g in owned_games}
        for game in recent_games:
            if game["appid"] not in owned_appids:
                # Add missing game from recent played
                # Add marker to indicate this came from recently played API
                game["_from_recent_api"] = True
                owned_games.append(game)
                owned_appids.add(game["appid"])
    except Exception:
        # If recently played fails, continue with just owned games
        pass
    
    return owned_games


async def fetch_player_summary(steam_id: str) -> Optional[dict]:
    url = f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/"
    params = {
        "key": settings.steam_api_key,
        "steamids": steam_id,
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    players = data.get("response", {}).get("players", [])
    return players[0] if players else None


async def _fetch_player_achievements_raw(
    steam_id: str, appid: int, client: Optional[httpx.AsyncClient] = None
) -> list[dict] | None:
    """
    The raw GetPlayerAchievements achievements[] list (apiname/achieved/
    unlocktime per entry, no names or descriptions — Steam only includes
    those via a separate, global GetSchemaForGame call, see
    fetch_achievement_schema below). Shared by fetch_achievements (counts
    only) and fetch_achievement_detail (full per-achievement rows), so the
    retry/429 handling lives in exactly one place.

    Returns None when the response is unusable (HTTP error, exhausted 429
    retries, transport error, success=false, or missing achievements list).

    `client`: an already-open AsyncClient to reuse (keep-alive connection
    pooling) — the library sync calls this once per owned game and opens
    its own client for the whole run rather than paying a fresh TCP/TLS
    handshake ~300 times. Omit it for a one-off call; a client is opened
    and closed for just that call, same as before.
    """
    url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
    params = {
        "key": settings.steam_api_key,
        "steamid": steam_id,
        "appid": appid,
        "format": "json",
    }

    async def _do_fetch(c: httpx.AsyncClient) -> dict | None:
        for attempt in range(4):
            try:
                resp = await c.get(url, params=params)
                if resp.status_code == 429:
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue
                if resp.status_code != 200:
                    return None
                return resp.json()
            except Exception:
                return None
        logger.warning(
            "GetPlayerAchievements rate-limited after retries (appid=%s)", appid
        )
        return None

    if client is not None:
        data = await _do_fetch(client)
    else:
        async with httpx.AsyncClient(timeout=15) as owned_client:
            data = await _do_fetch(owned_client)
    if data is None:
        return None

    ach_data = data.get("playerstats", {})
    if not isinstance(ach_data, dict):
        return None

    # Only treat explicit failure as unusable. Missing "success" is common when
    # achievements[] is present (otherwise `not ach_data.get("success")` was
    # falsy for None and we skipped all real updates).
    success = ach_data.get("success")
    if success is False or success == 0:
        return None

    if "achievements" not in ach_data:
        return None
    achievements = ach_data["achievements"]
    if not isinstance(achievements, list):
        return None
    return achievements


async def fetch_achievements(
    steam_id: str, appid: int, client: Optional[httpx.AsyncClient] = None
) -> dict | None:
    """
    Returns {total, unlocked, score} when Steam returns success + an achievements list.

    Returns None when the response is unusable. Callers must
    not overwrite stored stats with None — preserves last known values after rate limits.

    `client`: see _fetch_player_achievements_raw — pass one already-open
    AsyncClient when calling this in a loop (a library sync), omit it for a
    one-off call.
    """
    achievements = await _fetch_player_achievements_raw(steam_id, appid, client=client)
    if achievements is None:
        return None
    total = len(achievements)
    unlocked = sum(1 for a in achievements if isinstance(a, dict) and _achievement_is_unlocked(a))
    score = (unlocked / total * 100) if total > 0 else 0.0
    return {"total": total, "unlocked": unlocked, "score": round(score, 2)}


async def fetch_achievement_schema(appid: int) -> dict[str, dict] | None:
    """
    Achievement display names/descriptions for one game — global, per-game
    data, not per-user (unlike GetPlayerAchievements, which never carries a
    name or description). Returns {apiname: {"name": ..., "description":
    ...}}, or None on any failure — callers should proceed without detail
    rather than treat this as fatal, same discipline as fetch_achievements.

    Goes through the dedicated "steam_achievements" rate bucket, not the ad
    hoc retry loop the per-user endpoint above uses — this is a genuinely
    separate call fired lazily (see services/achievement_detail.py), not
    part of the regular library sync's own pacing.
    """
    from services.rate_limiter import acquire_async, Lane, RateLimitTimeout

    url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
    params = {"key": settings.steam_api_key, "appid": appid, "format": "json"}
    try:
        await acquire_async(settings.redis_url, "steam_achievements", lane=Lane.INTERACTIVE, timeout=15)
    except RateLimitTimeout:
        return None

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(url, params=params)
            if resp.status_code != 200:
                return None
            data = resp.json()
    except Exception:
        return None

    game_data = data.get("game", {}) if isinstance(data, dict) else {}
    stats = (game_data.get("availableGameStats") or {}) if isinstance(game_data, dict) else {}
    entries = stats.get("achievements")
    if not isinstance(entries, list):
        return None

    schema: dict[str, dict] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        apiname = entry.get("name")
        if not apiname:
            continue
        schema[apiname] = {
            "name": entry.get("displayName") or apiname,
            # Steam gives the "locked" description at this endpoint — the
            # unlocked one isn't separately exposed here, and the locked
            # wording is still real, useful copy for a still-locked
            # achievement (exactly the case a nudge cites).
            "description": entry.get("description"),
        }
    return schema


async def fetch_achievement_detail(steam_id: str, appid: int) -> list[dict] | None:
    """
    Every achievement for this game, joined with real names/descriptions
    and this user's own unlock state — the per-achievement detail
    GetPlayerAchievements alone can't provide. Returns None if either the
    schema or the per-user unlock data is unavailable; a partial join
    (unlock data with no matching schema entry) still emits a row with a
    None name/description rather than dropping it, since "unlocked or not"
    is still real, useful signal even without the label.
    """
    achievements = await _fetch_player_achievements_raw(steam_id, appid)
    if achievements is None:
        return None
    schema = await fetch_achievement_schema(appid) or {}

    entries = []
    for ach in achievements:
        if not isinstance(ach, dict):
            continue
        apiname = ach.get("apiname")
        if not apiname:
            continue
        detail = schema.get(apiname, {})
        unlock_ts = ach.get("unlocktime")
        entries.append({
            "external_key": apiname,
            "name": detail.get("name"),
            "description": detail.get("description"),
            "unlocked": _achievement_is_unlocked(ach),
            "unlocked_at": (
                datetime.fromtimestamp(unlock_ts, tz=timezone.utc)
                if isinstance(unlock_ts, (int, float)) and unlock_ts > 0 else None
            ),
        })
    return entries


def upsert_user(db: Session, steam_id: str, profile: dict) -> User:
    user = sync_state.user_for_identity(db, platforms.STEAM, steam_id)

    user.display_name = profile.get("personaname", "")
    user.avatar_url = profile.get("avatarfull", "")
    user.profile_url = profile.get("profileurl", "")

    sync_state.ensure_account(
        db, user, platforms.STEAM, steam_id,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        profile_url=user.profile_url,
    )
    db.commit()
    db.refresh(user)
    return user


def get_or_create_user_for_session(db: Session, steam_id: str) -> User:
    """Ensure a User row exists for proxied session requests before library sync completes.

    The Next.js proxy only forwards requests for a valid session; the steam_id in the URL
    matches the logged-in account. No external APIs are called.
    """
    # No display name is set here: the first sync fills it from the Steam
    # profile. Inventing one would show a fabricated identity until then.
    user = sync_state.user_for_identity(db, platforms.STEAM, steam_id)
    db.commit()
    db.refresh(user)
    logger.info("Created minimal User row for session steam_id=%s (pre-sync)", steam_id)
    return user


def upsert_game(db: Session, steam_game: dict) -> Game:
    appid = steam_game["appid"]
    game = db.query(Game).filter(Game.steam_appid == appid).first()
    is_new = game is None
    if is_new:
        game = Game(steam_appid=appid)
        db.add(game)

    # Once a game has a confirmed IGDB match, that match's own name is
    # authoritative — a platform's own catalog listing shouldn't silently
    # override an edition-specific IGDB match on every sync (see
    # psn_sync.py's upsert_game for the confirmed real-account case).
    if not game.igdb_id:
        game.name = steam_game.get("name", f"App {appid}")
    if steam_game.get("img_icon_url"):
        game.capsule_image = (
            f"https://media.steampowered.com/steamcommunity/public/images/apps/"
            f"{appid}/{steam_game['img_icon_url']}.jpg"
        )
    game.header_image = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg"

    if is_new:
        db.flush()
        db.add(GamePlatformRef(
            game_id=game.id,
            platform=platforms.STEAM,
            platform_game_id=str(appid),
        ))

    # flush, not commit — a per-game commit here meant ~297 round-trip
    # commits for one library sync. The caller commits periodically across
    # the whole batch instead; flush is enough to make `game`'s id and
    # updated columns visible to the rest of this request/task.
    db.flush()
    return game


async def upsert_user_game(
    db: Session,
    user: User,
    game: Game,
    steam_game: dict,
    achievements: dict | None,
    *,
    steam_id: Optional[str] = None,
) -> UserGame:
    ug = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game.id)
        .first()
    )
    if not ug:
        ug = UserGame(user_id=user.id, game_id=game.id)
        db.add(ug)

    db.flush()  # a new UserGame needs its id before a source can point at it

    rtime = steam_game.get("rtime_last_played")
    if rtime:
        last_played = datetime.fromtimestamp(rtime, tz=timezone.utc)
    elif steam_game.get("_from_recent_api") and not ug.last_played:
        # From GetRecentlyPlayedGames, which carries no rtime_last_played
        last_played = datetime.now(timezone.utc)
    else:
        last_played = None

    source = upsert_source(
        db,
        ug,
        platforms.STEAM,
        platform_game_id=str(game.steam_appid) if game.steam_appid else None,
        playtime_minutes=steam_game.get("playtime_forever", 0),
        last_played=last_played,
        achievements_unlocked=achievements["unlocked"] if achievements is not None else None,
        achievements_total=achievements["total"] if achievements is not None else None,
        completion_pct=float(achievements["score"]) if achievements is not None else None,
        platform_extra={"playtime_2weeks": steam_game.get("playtime_2weeks", 0)},
    )
    # recompute() already flushes — no separate commit/refresh needed here.
    # See upsert_game's matching comment: the caller commits periodically
    # across the whole sync batch instead of once per game.
    recompute(db, ug)
    await completion_capture.capture_completion_date_async(db, ug, source, steam_id=steam_id)
    return ug

