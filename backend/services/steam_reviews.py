"""
Steam Community Reviews fetcher.

Uses Valve's IUserReviewsService/GetAppReviews Web API (anonymous calls need
no key). It replaced the store.steampowered.com/appreviews endpoint, which now
redirects to an HTML page. Fetches the most "helpful" English reviews for a
given appid. Rate-limited to be a good citizen.
"""
import json
import logging

import httpx

from config import get_settings
from services.rate_limiter import acquire_async, penalize, Lane, RateLimitTimeout

logger = logging.getLogger(__name__)
settings = get_settings()

_STEAM_REVIEWS_URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"
_MAX_REVIEWS_PER_GAME = 30 # enough for solid training signal without over-fetching
#: Backoff applied to the whole steam_store bucket after a 429 — every
#: process sharing that bucket backs off together, not just this caller.
_RATE_LIMIT_PENALTY_SECONDS = 30


class SteamRateLimitError(Exception):
    """Steam returned 429 or similar — caller should back off."""


class SteamReviewsError(Exception):
    """The reviews call failed (HTTP error, redirect, network, or a reply that
    is not the expected JSON). This is NOT "the game has no reviews": callers
    must not record the game as exhausted or as having no reviews."""


async def fetch_reviews(
    steam_appid: int,
    num: int = _MAX_REVIEWS_PER_GAME,
    language: str = "english",
    *,
    lane: Lane = Lane.BACKGROUND,
) -> list[dict]:
    """
    Fetch the most-helpful reviews for a game from Steam.

    Returns a list of dicts with keys:
      review_id, review_text, voted_up, votes_helpful, author_playtime_hours
    (votes_helpful holds Steam's votes_up count, 0 when absent).

    Raises SteamRateLimitError when Steam returns 429 so callers can
    distinguish a transient failure from a game that genuinely has no reviews.
    Raises SteamReviewsError on any other failure, for the same reason.
    Raises RateLimitTimeout (propagated, not caught) when no steam_store
    budget frees up — this host is shared with storesearch/SteamSpy tag
    lookups, so a caller looping over many games should stop rather than
    keep asking a bucket every other caller is also waiting on.
    """
    reviews = []
    cursor = "*"

    async with httpx.AsyncClient(timeout=15) as client:
        while len(reviews) < num:
            input_json = {
                "appid": steam_appid,
                "filter": 0,          # most helpful
                "languages": [language],
                "review_type": 0,     # positive and negative
                "purchase_type": 1,   # Steam purchases and others
                "num_per_page": min(num, 100),
                "cursor": cursor,
            }
            await acquire_async(settings.redis_url, "steam_store", lane=lane)
            try:
                resp = await client.get(_STEAM_REVIEWS_URL, params={"input_json": json.dumps(input_json)})
                if resp.status_code == 429:
                    penalize(settings.redis_url, "steam_store", _RATE_LIMIT_PENALTY_SECONDS)
                    raise SteamRateLimitError(f"Rate-limited by Steam for appid {steam_appid}")
                resp.raise_for_status()
                data = resp.json()
            except SteamRateLimitError:
                raise
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Failed to fetch reviews for appid %s: %s", steam_appid, exc)
                raise SteamReviewsError(f"Steam reviews call failed for appid {steam_appid}: {exc}") from exc

            if not isinstance(data, dict):
                raise SteamReviewsError(f"Unexpected Steam reviews reply for appid {steam_appid}")
            # The Web API nests the payload under "response".
            body = data.get("response", data)
            if not isinstance(body, dict):
                raise SteamReviewsError(f"Unexpected Steam reviews reply for appid {steam_appid}")

            # Valve's JSON omits empty lists, so a missing key means no reviews.
            batch = body.get("reviews") or []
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
                    "votes_helpful": r.get("votes_up", 0) or 0,
                    "author_playtime_hours": round(
                        (r.get("author") or {}).get("playtime_forever", 0) / 60, 1
                    ),
                })
                if len(reviews) >= num:
                    break

            if len(reviews) >= num:
                break
            # Steam sends the next-page cursor inside "response", also on the
            # last page. A non-empty page without a usable new cursor is not
            # a clean "no more reviews" (that is an empty page), so fail
            # instead of letting the caller mark the game exhausted.
            new_cursor = body.get("cursor")
            if not new_cursor or new_cursor == cursor:
                raise SteamReviewsError(f"No next-page cursor in the Steam reply for appid {steam_appid}")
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
