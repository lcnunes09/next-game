"""
Steam Web API client.
Pure-Python helpers for fetching Steam data and upserting it into the DB.

Steam documents a quota of 100,000 Web API calls per day per key; per-second
limits are undocumented. Every api.steampowered.com request here draws a
token from the shared `steam_web` bucket (services/rate_limiter.py), so the
library sync, the Celery sync and on-demand achievement detail share one
budget across processes. Achievements are fetched for every owned game
(Steam often reports playtime_forever=0 while achievements still exist —
e.g. offline or sync lag), which makes a sync take roughly one second per
owned game. A 429 penalizes the shared bucket for Steam's Retry-After, so
every process backs off; on persistent failure the fetch returns None so
callers do not overwrite existing achievement stats with zeros.

Every request also goes through the shared call rules (`_steam_get`): a per-sync
and a per-day cap, Retry-After honoured, jittered backoff, and a rest after
repeated slow-downs. A sync that is stopped keeps going without further Steam
calls, so playtime still updates and stored achievements are left as they were.
"""
import asyncio
import logging
import time
import httpx
from sqlalchemy.orm import Session
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from models import User, Game, GamePlatformRef, UserGame
import platforms
from services import call_guard, call_policy, completion_capture, http_identity, sync_messages, sync_state
from services.library_rollup import compute_auto_status, recompute, upsert_source
from services.rate_limiter import Lane, RateLimitTimeout, acquire_async
from config import get_settings

settings = get_settings()
logger = logging.getLogger(__name__)

STEAM_API_BASE = "https://api.steampowered.com"
STEAM_WEB_BUCKET = "steam_web"

#: How long a call waits for a steam_web token. The background value must
#: exceed the longest a slow-down may drain the bucket plus the reserve's refill
#: time, or one penalty would turn the rest of a sync into budget timeouts.
_TOKEN_TIMEOUT = {Lane.BACKGROUND: 90.0, Lane.INTERACTIVE: 15.0}

#: Replaceable in tests so a stated wait does not take real time.
_sleep = asyncio.sleep


@dataclass
class FetchOutcome:
    """Why a GetPlayerAchievements call produced no list. Set only on failure.

    One of: no_token, rate_limited, http_<status>, transport_error,
    unusable_response, not_success, no_list. Never holds a URL or a key.
    """
    reason: Optional[str] = None


@dataclass
class SteamCallStats:
    """Per-sync counters for GetPlayerAchievements calls, for the summary log line."""
    requests: int = 0
    rate_limited: int = 0
    budget_timeouts: int = 0
    #: Why the shared rules stopped Steam calls for the rest of this sync, or None.
    stopped: Optional[str] = None
    budget: Optional[call_policy.CallBudget] = None

    def run_budget(self) -> call_policy.CallBudget:
        """The allowance of this sync (its per-sync cap counts from the first call)."""
        if self.budget is None:
            self.budget = call_policy.CallBudget(settings.redis_url, "steam_web")
        return self.budget


def stop_message(reason: Optional[str]) -> Optional[str]:
    """What to show when the shared rules stopped Steam calls part-way; None when nothing stopped."""
    if reason is None:
        return None
    if reason in (call_policy.SYNC_CAP, call_policy.DAILY_CAP):
        return sync_messages.STEAM_LIMIT_REACHED
    if reason == "failed":
        return sync_messages.STEAM_UNAVAILABLE
    return sync_messages.STEAM_THROTTLED


def log_sync_summary(
    steam_id: str, games: int, fetched: int, skipped: int, stats: SteamCallStats, elapsed: float
) -> None:
    """One line per Steam library sync, from either sync path."""
    logger.info(
        "Steam sync summary for %s: games=%d achievements_fetched=%d achievements_skipped=%d "
        "requests=%d rate_limited=%d budget_timeouts=%d elapsed=%.0fs",
        steam_id, games, fetched, skipped,
        stats.requests, stats.rate_limited, stats.budget_timeouts, elapsed,
    )


async def _acquire_steam_web(lane: Lane = Lane.BACKGROUND) -> None:
    await acquire_async(settings.redis_url, STEAM_WEB_BUCKET, lane=lane, timeout=_TOKEN_TIMEOUT[lane])


async def _steam_get(
    url: str,
    params: dict,
    *,
    client: Optional[httpx.AsyncClient] = None,
    lane: Lane = Lane.BACKGROUND,
    stats: Optional[SteamCallStats] = None,
    timeout: float = 15,
) -> httpx.Response:
    """
    One api.steampowered.com request under the shared call rules.

    The steam_web bucket still paces it (and reserves room for a person
    waiting); the shared guard adds the caps, Retry-After, backoff and rests. A
    person waiting gets one attempt, so a slow-down never holds them up.
    Raises `CallBlocked` (a cap, a rest or repeated slow-downs), `CallFailed`
    (server errors or dropped connections) or `RateLimitTimeout` (no token in
    time; nothing was sent). A 403 or 404 is an answer and comes back as a
    response: for Steam they mean a private profile or an unknown game.
    """
    budget = stats.run_budget() if stats is not None else call_policy.CallBudget(settings.redis_url, "steam_web")

    async def request() -> httpx.Response:
        if client is not None:
            response = await client.get(url, params=params, headers=http_identity.headers())
        else:
            async with httpx.AsyncClient(timeout=timeout) as own:
                response = await own.get(url, params=params, headers=http_identity.headers())
        if stats is not None and response.status_code == 429:
            stats.rate_limited += 1
        return response

    try:
        return await call_guard.guarded_call_async(
            settings.redis_url, budget, request,
            auth_statuses=(),
            retry_on=(httpx.TransportError,),
            sleep=_sleep,
            pace=lambda: _acquire_steam_web(lane),
            attempts=1 if lane is Lane.INTERACTIVE else None,
        )
    finally:
        if stats is not None:
            stats.requests = budget.sync_calls  # every attempt that went out, retries included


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


async def fetch_owned_games(steam_id: str, stats: Optional[SteamCallStats] = None) -> list[dict]:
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
    resp = await _steam_get(url, params, timeout=30, stats=stats)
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
        resp = await _steam_get(recent_url, recent_params, timeout=30, stats=stats)
        resp.raise_for_status()
        data = resp.json()
        recent_games = data.get("response", {}).get("games", [])
        
        # Merge recent games into owned games (avoid duplicates)
        # Note: GetRecentlyPlayedGames doesn't include rtime_last_played, so
        # these games keep no last-played time. The flag marks where they came from.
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


async def fetch_player_summary(steam_id: str, stats: Optional[SteamCallStats] = None) -> Optional[dict]:
    url = f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/"
    params = {
        "key": settings.steam_api_key,
        "steamids": steam_id,
        "format": "json",
    }
    resp = await _steam_get(url, params, stats=stats)
    resp.raise_for_status()
    data = resp.json()
    players = data.get("response", {}).get("players", [])
    return players[0] if players else None


async def _fetch_player_achievements_raw(
    steam_id: str,
    appid: int,
    client: Optional[httpx.AsyncClient] = None,
    *,
    lane: Lane = Lane.BACKGROUND,
    stats: Optional[SteamCallStats] = None,
    outcome: Optional[FetchOutcome] = None,
) -> list[dict] | None:
    """
    The raw GetPlayerAchievements achievements[] list (apiname/achieved/
    unlocktime per entry, no names or descriptions — Steam only includes
    those via a separate, global GetSchemaForGame call, see
    fetch_achievement_schema below). Shared by fetch_achievements (counts
    only) and fetch_achievement_detail (full per-achievement rows), so the
    retry/429 handling lives in exactly one place.

    Returns None when the response is unusable (HTTP error, exhausted 429
    retries, no steam_web token in time, transport error, success=false, or
    missing achievements list).

    `client`: an already-open AsyncClient to reuse (keep-alive connection
    pooling) — the library sync calls this once per owned game and opens
    its own client for the whole run rather than paying a fresh TCP/TLS
    handshake ~300 times. Omit it for a one-off call; a client is opened
    and closed for just that call, same as before.

    `lane`: BACKGROUND for the sync, INTERACTIVE when a user is waiting.
    Every HTTP attempt, retries included, costs one steam_web token.
    """
    url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
    params = {
        "key": settings.steam_api_key,
        "steamid": steam_id,
        "appid": appid,
        "format": "json",
    }

    def _fail(reason: str) -> None:
        if outcome is not None:
            outcome.reason = reason
        return None

    async def _do_fetch(c: Optional[httpx.AsyncClient]) -> dict | None:
        try:
            resp = await _steam_get(url, params, client=c, lane=lane, stats=stats)
        except RateLimitTimeout:
            if stats is not None:
                stats.budget_timeouts += 1
            logger.warning("GetPlayerAchievements: no steam_web token in time (appid=%s)", appid)
            return _fail("no_token")
        except call_policy.CallBlocked as exc:
            if stats is not None and stats.stopped is None:
                stats.stopped = exc.reason
            logger.warning("GetPlayerAchievements held back (%s) at appid=%s", exc.reason, appid)
            return _fail("rate_limited" if exc.reason == call_policy.THROTTLED else f"blocked_{exc.reason}")
        except call_guard.CallFailed as exc:
            return _fail(f"http_{exc.status}" if exc.status else "transport_error")
        except Exception:
            return _fail("transport_error")
        if resp.status_code != 200:
            return _fail(f"http_{resp.status_code}")
        try:
            return resp.json()
        except Exception:
            return _fail("transport_error")

    data = await _do_fetch(client)
    if data is None:
        return None

    ach_data = data.get("playerstats", {})
    if not isinstance(ach_data, dict):
        return _fail("unusable_response")

    # Only treat explicit failure as unusable. Missing "success" is common when
    # achievements[] is present (otherwise `not ach_data.get("success")` was
    # falsy for None and we skipped all real updates).
    success = ach_data.get("success")
    if success is False or success == 0:
        return _fail("not_success")

    if "achievements" not in ach_data:
        return _fail("no_list")
    achievements = ach_data["achievements"]
    if not isinstance(achievements, list):
        return _fail("unusable_response")
    return achievements


async def fetch_achievements(
    steam_id: str,
    appid: int,
    client: Optional[httpx.AsyncClient] = None,
    stats: Optional[SteamCallStats] = None,
) -> dict | None:
    """
    Returns {total, unlocked, score} when Steam returns success + an achievements list.

    Returns None when the response is unusable. Callers must
    not overwrite stored stats with None — preserves last known values after rate limits.

    `client`: see _fetch_player_achievements_raw — pass one already-open
    AsyncClient when calling this in a loop (a library sync), omit it for a
    one-off call. `stats`: one SteamCallStats shared across a sync's calls.
    """
    achievements = await _fetch_player_achievements_raw(steam_id, appid, client=client, stats=stats)
    if achievements is None:
        return None
    try:
        achievements = await _only_earnable(achievements, appid, client=client, lane=Lane.BACKGROUND, stats=stats)
    except call_policy.CallBlocked:
        # The total could not be checked against the live list, so nothing is saved for this game.
        return None
    return summarize_achievements(achievements)


#: Live achievement names and global unlock percentages per app id. The list
#: changes only when a developer patches the game, so a day is plenty, and it
#: spares a second Steam call per game on every sync.
_LIVE_NAMES_TTL_SECONDS = 24 * 3600
_live_names_cache: dict[int, tuple[float, frozenset]] = {}
_live_percentages_cache: dict[int, tuple[float, dict[str, float]]] = {}


async def fetch_global_achievement_percentages(
    appid: int, client: Optional[httpx.AsyncClient] = None, *, lane: Lane = Lane.BACKGROUND,
    stats: Optional[SteamCallStats] = None, raise_on_block: bool = False,
) -> dict[str, float] | None:
    """Global unlock percentages keyed by achievement apiname
    (GetGlobalAchievementPercentagesForApp, a public call that needs no key).

    Populates both the percentages cache and the live-names cache from the
    single response so callers never make a duplicate request.
    """
    cached = _live_percentages_cache.get(appid)
    if cached is not None and time.monotonic() - cached[0] < _LIVE_NAMES_TTL_SECONDS:
        return cached[1]

    url = f"{STEAM_API_BASE}/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v0002/"
    params = {"gameid": appid, "format": "json"}
    try:
        resp = await _steam_get(url, params, client=client, lane=lane, stats=stats)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except call_policy.CallBlocked as exc:
        if stats is not None and stats.stopped is None:
            stats.stopped = exc.reason
        if raise_on_block:
            raise
        return None
    except Exception:  # includes a token wait that ran out
        return None

    block = data.get("achievementpercentages") if isinstance(data, dict) else None
    entries = block.get("achievements") if isinstance(block, dict) else None
    if not isinstance(entries, list):
        return None
    percentages: dict[str, float] = {}
    for e in entries:
        if not isinstance(e, dict) or not e.get("name"):
            continue
        raw_pct = e.get("percent")
        try:
            pct = round(float(raw_pct), 2) if raw_pct is not None and not isinstance(raw_pct, bool) else None
        except (TypeError, ValueError):
            pct = None
        if pct is not None:
            percentages[e["name"]] = pct
    names = frozenset(e["name"] for e in entries if isinstance(e, dict) and e.get("name"))
    if not names:
        return None
    now = time.monotonic()
    _live_names_cache[appid] = (now, names)
    _live_percentages_cache[appid] = (now, percentages)
    return percentages


async def fetch_live_achievement_names(
    appid: int, client: Optional[httpx.AsyncClient] = None, *, lane: Lane = Lane.BACKGROUND,
    stats: Optional[SteamCallStats] = None, raise_on_block: bool = False,
) -> frozenset | None:
    """Names of the achievements Steam currently lists as live for a game
    (GetGlobalAchievementPercentagesForApp, a public call that needs no key).

    None when Steam did not give a usable list; callers then keep the player's
    own list as it is. Failures are never cached. With `raise_on_block`, a stop
    from the shared rules (a cap or a rest) is raised instead, so the caller can
    tell "Steam gave no list" from "no call was made" and not save a total it
    could not check.
    """
    cached = _live_names_cache.get(appid)
    if cached is not None and time.monotonic() - cached[0] < _LIVE_NAMES_TTL_SECONDS:
        return cached[1]
    percentages = await fetch_global_achievement_percentages(
        appid, client=client, lane=lane, stats=stats, raise_on_block=raise_on_block,
    )
    if percentages is None:
        return None
    cached = _live_names_cache.get(appid)
    return cached[1] if cached is not None else frozenset(percentages.keys())


_UNSET = object()


async def _only_earnable(
    achievements: list, appid: int, client: Optional[httpx.AsyncClient] = None, *, lane: Lane,
    stats: Optional[SteamCallStats] = None, live_names: object = _UNSET,
) -> list:
    """Drop locked achievements Steam does not list as live (see
    services/achievement_totals.py). Anything unclear leaves the list as is."""
    from services.achievement_totals import earnable_subset

    has_locked = any(isinstance(a, dict) and not _achievement_is_unlocked(a) for a in achievements)
    if not has_locked:
        return achievements
    if live_names is _UNSET:
        live = await fetch_live_achievement_names(
            appid, client, lane=lane, stats=stats, raise_on_block=stats is not None
        )
    else:
        live = live_names  # type: ignore[assignment]
    kept, _ = earnable_subset(achievements, live)
    return kept


def summarize_achievements(achievements: list[dict]) -> dict:
    """{total, unlocked, score} for a GetPlayerAchievements achievements[] list."""
    total = len(achievements)
    unlocked = sum(1 for a in achievements if isinstance(a, dict) and _achievement_is_unlocked(a))
    score = (unlocked / total * 100) if total > 0 else 0.0
    return {"total": total, "unlocked": unlocked, "score": round(score, 2)}


async def fetch_achievement_schema(appid: int, *, lane: Lane = Lane.INTERACTIVE) -> dict[str, dict] | None:
    """
    Achievement display names/descriptions for one game — global, per-game
    data, not per-user (unlike GetPlayerAchievements, which never carries a
    name or description). Returns {apiname: {"name": ..., "description":
    ...}}, or None on any failure — callers should proceed without detail
    rather than treat this as fatal, same discipline as fetch_achievements.

    Fired lazily when a user opens a game (see services/achievement_detail.py),
    so it draws from steam_web on the interactive lane. The background
    unlock-date fetch passes the background lane instead.
    """
    url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
    params = {"key": settings.steam_api_key, "appid": appid, "format": "json"}
    try:
        resp = await _steam_get(url, params, lane=lane)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:  # includes a stop from the shared rules and a token wait that ran out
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
            "hidden": bool(entry.get("hidden")),
            "icon_url": entry.get("icon"),
        }
    return schema


async def fetch_achievement_detail(steam_id: str, appid: int, *, lane: Lane = Lane.INTERACTIVE) -> list[dict] | None:
    """
    Every achievement for this game, joined with real names/descriptions
    and this user's own unlock state — the per-achievement detail
    GetPlayerAchievements alone can't provide. Returns None if either the
    schema or the per-user unlock data is unavailable; a partial join
    (unlock data with no matching schema entry) still emits a row with a
    None name/description rather than dropping it, since "unlocked or not"
    is still real, useful signal even without the label.
    """
    achievements = await _fetch_player_achievements_raw(steam_id, appid, lane=lane)
    if achievements is None:
        return None
    raw_percentages = await fetch_global_achievement_percentages(appid, lane=lane)
    cached_names = _live_names_cache.get(appid)
    live_names = (
        cached_names[1]
        if cached_names is not None and raw_percentages is not None
        else (frozenset(raw_percentages.keys()) if raw_percentages is not None else None)
    )
    achievements = await _only_earnable(achievements, appid, lane=lane, live_names=live_names)
    percentages = raw_percentages or {}
    schema = await fetch_achievement_schema(appid, lane=lane) or {}

    entries = []
    for ach in achievements:
        if not isinstance(ach, dict):
            continue
        apiname = ach.get("apiname")
        if not apiname:
            continue
        detail = schema.get(apiname, {})
        unlock_ts = ach.get("unlocktime")
        rarity_pct = percentages.get(apiname)
        entries.append({
            "external_key": apiname,
            "name": detail.get("name"),
            "description": detail.get("description"),
            "unlocked": _achievement_is_unlocked(ach),
            "unlocked_at": (
                datetime.fromtimestamp(unlock_ts, tz=timezone.utc)
                if isinstance(unlock_ts, (int, float)) and unlock_ts > 0 else None
            ),
            "rarity_pct": rarity_pct,
            "is_rare": (rarity_pct < 10.0) if rarity_pct is not None else None,
            "icon_url": detail.get("icon_url"),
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

    # Only Steam's own timestamp is a last-played time. GetRecentlyPlayedGames
    # carries none, so the sync day is never stored as one: it would count as a
    # play day without evidence (specs/year-wrap-up-truthful-data.md).
    rtime = steam_game.get("rtime_last_played")
    last_played = datetime.fromtimestamp(rtime, tz=timezone.utc) if rtime else None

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

