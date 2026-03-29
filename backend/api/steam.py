"""
Steam Web API client.
Pure-Python helpers for fetching Steam data and upserting it into the DB.

Steam API rate limits are not publicly documented but community experience
puts the practical limit at ~200 requests / 5 minutes per API key.
We mitigate this by:
  - Only fetching achievements for games with recorded playtime.
  - Inserting a 150 ms pause every 10 achievement calls.
  - Gracefully returning empty achievement data on 429 / errors.
"""
import asyncio
import httpx
from sqlalchemy.orm import Session
from datetime import datetime, timezone, timezone
from typing import Optional

from models import User, Game, UserGame
from config import get_settings

settings = get_settings()

STEAM_API_BASE = "https://api.steampowered.com"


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


_EMPTY_ACH = {"total": 0, "unlocked": 0, "score": 0.0}


async def fetch_achievements(steam_id: str, appid: int) -> dict:
    """
    Returns {total, unlocked, score} achievement stats.
    Returns empty dict on rate-limit (429) or any error so the
    caller can continue without crashing the sync.
    """
    url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
    params = {
        "key": settings.steam_api_key,
        "steamid": steam_id,
        "appid": appid,
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(url, params=params)
            if resp.status_code == 429:
                # Rate limited — wait briefly then return empty so sync continues
                await asyncio.sleep(1.0)
                return _EMPTY_ACH
            data = resp.json()
        except Exception:
            return _EMPTY_ACH

    ach_data = data.get("playerstats", {})
    if not ach_data.get("success") or "achievements" not in ach_data:
        return _EMPTY_ACH

    achievements = ach_data["achievements"]
    total = len(achievements)
    unlocked = sum(1 for a in achievements if a.get("achieved") == 1)
    score = (unlocked / total * 100) if total > 0 else 0.0
    return {"total": total, "unlocked": unlocked, "score": round(score, 2)}


def upsert_user(db: Session, steam_id: str, profile: dict) -> User:
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        user = User(steam_id=steam_id)
        db.add(user)

    user.display_name = profile.get("personaname", "")
    user.avatar_url = profile.get("avatarfull", "")
    user.profile_url = profile.get("profileurl", "")
    db.commit()
    db.refresh(user)
    return user


def upsert_game(db: Session, steam_game: dict) -> Game:
    appid = steam_game["appid"]
    game = db.query(Game).filter(Game.steam_appid == appid).first()
    if not game:
        game = Game(steam_appid=appid)
        db.add(game)

    game.name = steam_game.get("name", f"App {appid}")
    if steam_game.get("img_icon_url"):
        game.capsule_image = (
            f"https://media.steampowered.com/steamcommunity/public/images/apps/"
            f"{appid}/{steam_game['img_icon_url']}.jpg"
        )
    game.header_image = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg"
    db.commit()
    db.refresh(game)
    return game


def upsert_user_game(db: Session, user: User, game: Game, steam_game: dict, achievements: dict) -> UserGame:
    ug = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game.id)
        .first()
    )
    if not ug:
        ug = UserGame(user_id=user.id, game_id=game.id)
        db.add(ug)

    ug.playtime_minutes = steam_game.get("playtime_forever", 0)
    ug.playtime_2weeks = steam_game.get("playtime_2weeks", 0)
    ug.achievement_count = achievements["total"]
    ug.achievement_unlocked = achievements["unlocked"]
    ug.achievement_score = achievements["score"]

    # Auto-assign status from Steam data unless the user has manually overridden it.
    # paused/abandoned are never auto-assigned — they can only be set by the user.
    if not ug.status_locked:
        minutes = ug.playtime_minutes
        ach_total = achievements["total"]
        ach_score = achievements["score"]
        if minutes == 0:
            ug.status = "backlog"
        elif ach_total > 0 and ach_score == 100.0:
            ug.status = "played"
        else:
            ug.status = "playing"

    rtime = steam_game.get("rtime_last_played")
    if rtime:
        ug.last_played = datetime.fromtimestamp(rtime, tz=timezone.utc)
    elif steam_game.get("_from_recent_api"):
        # Game came from GetRecentlyPlayedGames (no rtime_last_played field)
        # Best we can do: mark it as played recently but don't overwrite existing timestamp
        # This way it shows in recently played but maintains relative order if we had a timestamp before
        if not ug.last_played:
            # Only set if we don't have a timestamp yet
            ug.last_played = datetime.now(timezone.utc)

    db.commit()
    db.refresh(ug)
    return ug

