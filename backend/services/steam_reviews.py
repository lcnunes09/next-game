"""
Steam Community Reviews fetcher.

Uses the public Steam Store reviews endpoint — no API key required.
Fetches the most "helpful" English reviews for a given appid.
Rate-limited to be a good citizen.
"""
import logging
from typing import Optional

import httpx

from config import get_settings
from services.rate_limiter import acquire_async, penalize, Lane, RateLimitTimeout

logger = logging.getLogger(__name__)
settings = get_settings()

_STEAM_REVIEWS_URL = "https://store.steampowered.com/appreviews/{appid}"
_MAX_REVIEWS_PER_GAME = 30 # enough for solid training signal without over-fetching
#: Backoff applied to the whole steam_store bucket after a 429 — every
#: process sharing that bucket backs off together, not just this caller.
_RATE_LIMIT_PENALTY_SECONDS = 30


class SteamRateLimitError(Exception):
    """Steam returned 429 or similar — caller should back off."""


async def fetch_reviews(
    steam_appid: int,
    num: int = _MAX_REVIEWS_PER_GAME,
    language: str = "english",
    *,
    lane: Lane = Lane.BACKGROUND,
) -> list[dict]:
    """
    Fetch the most-helpful reviews for a game from the Steam store.

    Returns a list of dicts with keys:
      review_id, review_text, voted_up, votes_helpful, author_playtime_hours

    Raises SteamRateLimitError when Steam returns 429 so callers can
    distinguish a transient failure from a game that genuinely has no reviews.
    Raises RateLimitTimeout (propagated, not caught) when no steam_store
    budget frees up — this host is shared with storesearch/SteamSpy tag
    lookups, so a caller looping over many games should stop rather than
    keep asking a bucket every other caller is also waiting on.
    """
    params = {
        "json": "1",
        "filter": "helpful",
        "language": language,
        "num_per_page": min(num, 100),
        "review_type": "all",
        "purchase_type": "all",
    }
    url = _STEAM_REVIEWS_URL.format(appid=steam_appid)
    reviews = []
    cursor = "*"

    async with httpx.AsyncClient(timeout=15) as client:
        while len(reviews) < num:
            params["cursor"] = cursor
            await acquire_async(settings.redis_url, "steam_store", lane=lane)
            try:
                resp = await client.get(url, params=params)
                if resp.status_code == 429:
                    penalize(settings.redis_url, "steam_store", _RATE_LIMIT_PENALTY_SECONDS)
                    raise SteamRateLimitError(f"Rate-limited by Steam for appid {steam_appid}")
                resp.raise_for_status()
                data = resp.json()
            except SteamRateLimitError:
                raise
            except Exception as exc:
                logger.warning("Failed to fetch reviews for appid %s: %s", steam_appid, exc)
                break

            batch = data.get("reviews", [])
            if not batch:
                break

            for r in batch:
                text = (r.get("review") or "").strip()
                if len(text) < 80:          # skip very short reviews
                    continue
                if len(text) > 3000:
                    text = text[:3000]      # cap length

                reviews.append({
                    "review_id": str(r.get("recommendationid", "")),
                    "review_text": text,
                    "voted_up": bool(r.get("voted_up", True)),
                    "votes_helpful": r.get("votes_helpful", 0),
                    "author_playtime_hours": round(
                        r.get("author", {}).get("playtime_forever", 0) / 60, 1
                    ),
                })
                if len(reviews) >= num:
                    break

            new_cursor = data.get("cursor")
            if not new_cursor or new_cursor == cursor or not data.get("query_summary", {}).get("num_reviews", 1):
                break
            cursor = new_cursor

    return reviews


# ── Training pair generation ─────────────────────────────────────────────────

def build_training_pair(game_name: str, game_meta: dict, review: dict) -> tuple[str, str]:
    """
    Convert a review + game metadata into an (input, output) training pair
    in the Alpaca instruction format used by unsloth/LoRA fine-tuning.

    input  = structured prompt describing the game
    output = the review text rewritten as a concise game insight
    """
    genres_str = ", ".join(game_meta.get("genres", [])[:4]) or "Unknown"
    themes_str = ", ".join(game_meta.get("themes", [])[:3])
    modes_str  = ", ".join(game_meta.get("game_modes", [])[:2])
    dev_str    = game_meta.get("developer", "")
    hours      = review["author_playtime_hours"]
    sentiment  = "positive" if review["voted_up"] else "negative"

    training_input = (
        f"Game: {game_name}\n"
        f"Genres: {genres_str}\n"
        + (f"Themes: {themes_str}\n" if themes_str else "")
        + (f"Modes: {modes_str}\n"   if modes_str  else "")
        + (f"Developer: {dev_str}\n" if dev_str     else "")
        + f"Reviewer playtime: {hours}h | Sentiment: {sentiment}\n\n"
        f"Write a concise, honest insight about this game based on a player "
        f"who has {hours} hours in it and {'recommends' if review['voted_up'] else 'does not recommend'} it."
    )
    training_output = review["review_text"]

    return training_input, training_output
