"""
HowLongToBeat integration.
Uses howlongtobeatpy scraper library — cache aggressively, no official API.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from database import get_db
from models import Game
from config import get_settings
from services.rate_limiter import acquire_async, Lane, RateLimitTimeout

router = APIRouter()
settings = get_settings()

#: Below the 0.7 confidence bar, still accept a match if one title is a
#: clean prefix of the other — a very common case where a storefront's
#: canonical name ("Wagotabi") is a subtitle-free prefix of HLTB's fuller
#: listed title ("Wagotabi: A Japanese Journey"). SequenceMatcher's
#: char-overlap ratio scores that around 0.44 despite it being an obvious
#: match to a human. HLTB's own library floor is 0.4, so this never accepts
#: below that either.
_HLTB_PREFIX_MIN_SIMILARITY = 0.4
_HLTB_PREFIX_MIN_LENGTH = 4


def _is_boundary_prefix_match(name_a: str, name_b: str) -> bool:
    """
    True if the shorter of the two names is a prefix of the longer one,
    ending at a real word boundary — not just more letters. "Wagotabi" is a
    boundary-prefix of "Wagotabi: A Japanese Journey" (boundary ":"), but
    "Doom" is NOT a boundary-prefix of "Doomsday" (the next character
    continues the same word) — accepting that would misattribute a
    completely different game's completion times.
    """
    a, b = name_a.strip().lower(), name_b.strip().lower()
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) < _HLTB_PREFIX_MIN_LENGTH or not longer.startswith(shorter):
        return False
    rest = longer[len(shorter):]
    return rest == "" or not rest[0].isalnum()


async def fetch_hltb_times(
    game_name: str, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> dict:
    """Search HLTB by name, return main/extra/completionist hours or None."""
    await acquire_async(settings.redis_url, "hltb", lane=lane, timeout=timeout)
    try:
        from howlongtobeatpy import HowLongToBeat
        results = await HowLongToBeat().async_search(game_name)
        if not results:
            return {}
        best = max(results, key=lambda r: r.similarity)
        confident = best.similarity >= 0.7 or (
            best.similarity >= _HLTB_PREFIX_MIN_SIMILARITY
            and _is_boundary_prefix_match(game_name, best.game_name)
        )
        if not confident:
            return {}
        return {
            "hltb_main": best.main_story if best.main_story and best.main_story > 0 else None,
            "hltb_extra": best.main_extra if best.main_extra and best.main_extra > 0 else None,
            "hltb_completionist": best.completionist if best.completionist and best.completionist > 0 else None,
        }
    except Exception:
        return {}


async def enrich_game_hltb(
    game: Game, db: Session, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> bool:
    times = await fetch_hltb_times(game.name, lane=lane, timeout=timeout)
    if times:
        game.hltb_main = times.get("hltb_main")
        game.hltb_extra = times.get("hltb_extra")
        game.hltb_completionist = times.get("hltb_completionist")
    game.hltb_enriched_at = datetime.now(timezone.utc)
    db.commit()
    return bool(times)


@router.post("/enrich/{steam_appid}")
async def enrich_hltb_endpoint(steam_appid: int, db: Session = Depends(get_db)):
    game = db.query(Game).filter(Game.steam_appid == steam_appid).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    success = await enrich_game_hltb(game, db)
    return {
        "success": success,
        "steam_appid": steam_appid,
        "hltb_main": game.hltb_main,
        "hltb_extra": game.hltb_extra,
        "hltb_completionist": game.hltb_completionist,
    }


@router.post("/enrich-all")
async def enrich_all_hltb(db: Session = Depends(get_db)):
    games = db.query(Game).filter(Game.hltb_enriched_at.is_(None)).limit(30).all()
    results = []
    for game in games:
        try:
            success = await enrich_game_hltb(game, db, lane=Lane.BACKGROUND)
        except RateLimitTimeout:
            break
        results.append({"appid": game.steam_appid, "success": success})
    return {"enriched": len(results), "results": results}
