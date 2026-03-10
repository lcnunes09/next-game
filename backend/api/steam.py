"""
Steam Web API client and router.
Handles library sync, achievements, and player summaries.
"""
import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime
from typing import Optional

from database import get_db
from models import User, Game, UserGame
from config import get_settings

router = APIRouter()
settings = get_settings()

STEAM_API_BASE = "https://api.steampowered.com"


async def fetch_owned_games(steam_id: str) -> list[dict]:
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
    return data.get("response", {}).get("games", [])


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


async def fetch_achievements(steam_id: str, appid: int) -> dict:
    """Returns {total: int, unlocked: int, score: float} achievement stats."""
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
            data = resp.json()
        except Exception:
            return {"total": 0, "unlocked": 0, "score": 0.0}

    ach_data = data.get("playerstats", {})
    if not ach_data.get("success") or "achievements" not in ach_data:
        return {"total": 0, "unlocked": 0, "score": 0.0}

    achievements = ach_data["achievements"]
    total = len(achievements)
    unlocked = sum(1 for a in achievements if a.get("achieved") == 1)
    score = (unlocked / total * 100) if total > 0 else 0.0
    return {"total": total, "unlocked": unlocked, "score": round(score, 2)}


async def fetch_recently_played(steam_id: str) -> list[dict]:
    url = f"{STEAM_API_BASE}/IPlayerService/GetRecentlyPlayedGames/v0001/"
    params = {
        "key": settings.steam_api_key,
        "steamid": steam_id,
        "count": 20,
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    return data.get("response", {}).get("games", [])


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

    if ug.playtime_minutes > 0 and ug.status == "backlog":
        ug.status = "played"

    rtime = steam_game.get("rtime_last_played")
    if rtime:
        ug.last_played = datetime.utcfromtimestamp(rtime)

    db.commit()
    db.refresh(ug)
    return ug


@router.post("/sync/{steam_id}")
async def sync_library(steam_id: str, db: Session = Depends(get_db)):
    """Sync a user's Steam library. Called by Celery task or directly."""
    profile = await fetch_player_summary(steam_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Steam profile not found or private")

    user = upsert_user(db, steam_id, profile)
    games_raw = await fetch_owned_games(steam_id)

    synced = []
    for sg in games_raw:
        game = upsert_game(db, sg)
        ach = await fetch_achievements(steam_id, sg["appid"])
        upsert_user_game(db, user, game, sg, ach)
        synced.append(sg["appid"])

    user.last_sync_at = datetime.utcnow()
    db.commit()

    return {"synced": len(synced), "steam_id": steam_id}
