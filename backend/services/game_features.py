"""
Game feature extraction service for enhanced recommendation system.

Phase 0A: Extract Steam tags, popularity score, and review sentiment score.
"""

import logging
import re
from typing import Optional
import httpx
from sqlalchemy.orm import Session

from models import Game, GameReview
from config import get_settings
from services.rate_limiter import acquire, Lane, RateLimitTimeout

logger = logging.getLogger(__name__)
settings = get_settings()


def extract_steam_tags(
    steam_appid: int, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> Optional[list[str]]:
    """
    Fetch the actual user-voted community tags for a game (the ones shown on
    its Steam store page — "Souls-like", "Roguelike", "Difficult",
    "Metroidvania", etc.), via SteamSpy's free public mirror of that data.

    Steam's own appdetails API only exposes generic store *categories*
    (Single-player, Steam Achievements, Full Controller Support) and genres
    (Action, RPG) — useful for filtering, but carrying no genuine
    mechanic/difficulty signal. Community tags are what player actually
    describe a game as, which is what both the similarity model and the AI
    explanations need to compare "how hard/how similar" beyond broad genre
    buckets.

    Raises `RateLimitTimeout` (rather than swallowing it like every other
    failure here) so a caller can tell "no budget right now, try again
    later" apart from "asked SteamSpy and there was nothing there" — the
    two must not both collapse into the same `None`, or a caller that stamps
    `[]` on `None` would permanently mark a merely-rate-limited game as
    "checked, no tags" and never retry it.
    """
    try:
        acquire(settings.redis_url, "steamspy", lane=lane, timeout=timeout)
        response = httpx.get(
            "https://steamspy.com/api.php",
            params={"request": "appdetails", "appid": steam_appid},
            timeout=10.0,
        )
        response.raise_for_status()
        data = response.json()

        tags = data.get("tags")
        if not tags or not isinstance(tags, dict):
            return None

        # tags: {tag_name: vote_count} — sorted by votes, most agreed-upon first
        ranked = sorted(tags.items(), key=lambda kv: kv[1], reverse=True)
        return [name for name, _ in ranked[:12]] or None

    except RateLimitTimeout:
        raise
    except Exception as e:
        logger.warning("Failed to fetch Steam community tags for appid %s: %s", steam_appid, e)
        return None


# Store feature categories that show up in the stored tag list for some
# games — confirmed live: Terraria's first eight are "Single-player,
# Multi-player, PvP, Online PvP, Co-op, Online Co-op, Steam Achievements,
# Full controller support", with its real descriptors (Sandbox, Survival,
# Crafting, Open World) sitting past the [:8] slice every prompt used to
# take. Exactly the "generic store categories" the docstring above says
# carry no mechanic/difficulty signal — filtered BEFORE slicing.
STEAM_FEATURE_TAGS = frozenset(t.lower() for t in (
    "Single-player", "Singleplayer", "Multi-player", "Multiplayer", "Co-op", "Online Co-op", "Local Co-op",
    "Online PvP", "PvP", "Local Multiplayer", "Cross-Platform Multiplayer", "Shared/Split Screen",
    "Steam Achievements", "Steam Trading Cards", "Steam Cloud", "Steam Workshop", "Steam Leaderboards", "Stats",
    "Full controller support", "Partial Controller Support", "Controller", "Remote Play on TV",
    "Remote Play Together", "Family Sharing", "In-App Purchases", "Includes level editor",
    "Captions available", "Early Access", "Free to Play",
))


def descriptor_tags(tags, limit: int = 8) -> list[str]:
    """Community descriptors only (Sandbox, Survival, Story Rich, ...) —
    store feature categories stripped before the slice, so a game whose
    top-voted tags are all features still yields its real descriptors."""
    if not isinstance(tags, list):
        return []
    return [t for t in tags if isinstance(t, str) and t.lower() not in STEAM_FEATURE_TAGS][:limit]


# Generic industry release-type terms, not specific game titles — matched
# as a literal trailing phrase, optionally preceded by ":" or "-". Ordered
# longest-first so "game of the year edition" is tried before "edition"
# alone would otherwise win a shorter, greedier match.
_EDITION_SUFFIX_PHRASES = sorted(
    [
        "game of the year edition", "director's cut", "directors cut",
        "ultimate edition", "definitive edition", "deluxe edition",
        "enhanced edition", "complete edition", "goty edition",
        "anniversary edition", "remastered", "remaster",
    ],
    key=len,
    reverse=True,
)
_EDITION_SUFFIX_RE = re.compile(
    r"^(.*?)\s*(?:[:\-]\s*)?(?:" + "|".join(re.escape(p) for p in _EDITION_SUFFIX_PHRASES) + r")\s*$",
    re.IGNORECASE,
)


def _normalize_edition_suffix(name: str) -> str:
    """
    Strip a trailing edition qualifier — "Title: Ultimate Edition", "Title -
    Director's Cut", or (Steam's own frequent style) "Title DIRECTOR'S CUT"
    with no punctuation at all — so a console library's edition-specific
    name can still match Steam's listing, which often uses a different
    edition suffix or none.

    Matches only a fixed list of known release-type phrases, never a bare
    punctuation split — "Elden Ring: Nightreign" must NOT collapse to
    "Elden Ring", since Nightreign is a genuinely separate game, not an
    edition of the original, and nothing in the phrase list matches it.
    """
    match = _EDITION_SUFFIX_RE.match(name.strip())
    base = match.group(1) if match else name
    return base.strip().lower()


def resolve_steam_appid_by_name(
    name: str, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> Optional[int]:
    """
    Best-effort: find a game's Steam appid by name via Steam's public
    storefront search, for TAG LOOKUP ONLY — never used to imply the player
    owns it on Steam, or written to Game.steam_appid.

    Needed because a library entry can come from Xbox/PlayStation alone
    (no Steam appid on record) while the title still genuinely exists on
    Steam and carries the community tags (Souls-like, Roguelike, Difficult)
    that make the AI explanations specific — e.g. Elden Ring played on PS5
    would otherwise never get that signal.

    Searches by the normalized (edition-suffix-stripped) title — Steam's
    search can return zero results for a full "Title: Ultimate Edition"
    query that resolves cleanly on the base title alone. Scans every
    returned item (not just the top hit) for one whose own normalized name
    exactly matches the query's — Steam's relevance ranking sometimes puts
    a sequel above the actual title being searched for (e.g. "Death
    Stranding" search ranking "Death Stranding 2" first). Requires an exact
    match on some result, never a fuzzy one, since a wrong attribution
    would poison that game's tags with a completely different title's data.
    """
    try:
        normalized_query = _normalize_edition_suffix(name)
        acquire(settings.redis_url, "steam_store", lane=lane, timeout=timeout)
        response = httpx.get(
            "https://store.steampowered.com/api/storesearch",
            params={"term": normalized_query, "cc": "us", "l": "en"},
            timeout=10.0,
        )
        response.raise_for_status()
        data = response.json()
        for item in data.get("items") or []:
            item_name = item.get("name")
            if isinstance(item_name, str) and _normalize_edition_suffix(item_name) == normalized_query:
                return item.get("id")
        return None
    except RateLimitTimeout:
        raise
    except Exception as e:
        logger.warning("Steam appid resolution failed for %r: %s", name, e)
        return None


def fetch_steam_appdetails(
    appid: int, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0
) -> Optional[dict]:
    """
    Look up a Steam app's own name/header image by id, regardless of
    whether the current user owns it — needed for a game identified by a
    pasted store.steampowered.com link but owned on a different platform
    (a PS5-only title, say), where Steam's owned-games API has nothing to
    offer at all.

    Returns None for a delisted/invalid/regionally-unavailable appid
    (Steam's own `success: false` on that id) as well as on any network
    failure — both read the same to a caller deciding whether to create a
    catalog entry, so there is no need to distinguish them here.
    """
    try:
        acquire(settings.redis_url, "steam_store", lane=lane, timeout=timeout)
        response = httpx.get(
            "https://store.steampowered.com/api/appdetails",
            params={"appids": appid, "cc": "us", "l": "en"},
            timeout=10.0,
        )
        response.raise_for_status()
        entry = response.json().get(str(appid)) or {}
        if not entry.get("success"):
            return None
        data = entry.get("data") or {}
        name = data.get("name")
        if not name:
            return None
        return {"name": name, "header_image": data.get("header_image")}
    except RateLimitTimeout:
        raise
    except Exception as e:
        logger.warning("Steam appdetails lookup failed for appid=%s: %s", appid, e)
        return None


def calculate_popularity_score(review_count: Optional[int]) -> Optional[float]:
    """
    Normalize review count into a 0-1 popularity score.
    Uses log scale to prevent mega-popular games from dominating.

    Formula: log(1 + review_count) / log(1 + MAX_REVIEWS)
    where MAX_REVIEWS is a reasonable upper bound (e.g., 500k reviews).

    None only means "no input to compute from" (review_count itself
    missing) — a review_count of exactly 0 is a real, known value (zero
    ratings) and must return a real 0.0, not None. Confirmed live: a
    catalog game with igdb_rating_count=0 kept returning None here forever
    (a legitimate score, structurally unreachable), which games_needing_
    steam_features's `popularity_score IS NULL` clause read as "never
    attempted" — the same "spins in place instead of progressing" bug
    already fixed for review coverage (reviews_exhausted_at) and embedding
    coverage (metadata_embedded_at), reintroduced here for a third field
    that was never given its own "attempted, genuinely zero" value.
    """
    if review_count is None:
        return None
    if review_count <= 0:
        return 0.0

    MAX_REVIEWS = 500_000
    import math
    score = math.log(1 + review_count) / math.log(1 + MAX_REVIEWS)
    return min(1.0, max(0.0, score))


def calculate_sentiment_score(positive_reviews: Optional[int], negative_reviews: Optional[int]) -> Optional[float]:
    """
    Calculate review sentiment as: (% positive - % negative).
    Returns a score in range [-1.0, 1.0].
    
    Examples:
    - 90% positive, 10% negative → 0.80
    - 50% positive, 50% negative → 0.00
    - 30% positive, 70% negative → -0.40
    """
    if positive_reviews is None or negative_reviews is None:
        return None
    
    total = positive_reviews + negative_reviews
    if total == 0:
        return None
    
    pct_positive = positive_reviews / total
    pct_negative = negative_reviews / total
    return pct_positive - pct_negative


def real_review_vote_counts(db: Session, steam_appid: int) -> Optional[tuple[int, int]]:
    """
    (positive, negative) counts from actual ingested Steam reviews
    (GameReview.voted_up) for this game, or None if enrich_reviews_task
    hasn't reached it yet — it runs hourly across the whole Steam-appid
    catalog, so coverage grows on its own; this just reports what exists
    right now.
    """
    positive = db.query(GameReview).filter(
        GameReview.steam_appid == steam_appid, GameReview.voted_up.is_(True)
    ).count()
    negative = db.query(GameReview).filter(
        GameReview.steam_appid == steam_appid, GameReview.voted_up.is_(False)
    ).count()
    if positive + negative == 0:
        return None
    return positive, negative


def enrich_game_features(
    game: Game, db: Session, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> None:
    """
    Enrich a game with Phase 0A features: steam_tags, popularity_score, review_sentiment_score.
    Modifies the game object in place and commits.

    A `RateLimitTimeout` from either Steam call propagates out uncaught —
    the line that would stamp `steam_tags` never runs, so the game is left
    exactly as it was (still `None`, not wrongly marked `[]`) for a later
    attempt to pick up. Callers looping over many games should catch it and
    stop the loop rather than treat it as this one game's failure.
    """
    if game.steam_appid is not None:
        if game.steam_tags is None:
            tags = extract_steam_tags(game.steam_appid, lane=lane, timeout=timeout)
            # [] (not None) marks the attempt as made even when nothing came
            # back — leaving it None would have every future enrichment
            # pass (this function is called from a periodic batch job and
            # from lazy per-request loads) retry the same ungettable game
            # forever, at the expense of games that could actually resolve.
            game.steam_tags = tags or []
            if tags:
                logger.info("Extracted %d Steam tags for %s", len(tags), game.name)
    elif game.steam_tags is None and game.name:
        # Xbox/PlayStation-only entry — the title may still exist on Steam
        # even though this account doesn't own it there (see
        # resolve_steam_appid_by_name).
        resolved_appid = resolve_steam_appid_by_name(game.name, lane=lane, timeout=timeout)
        tags = extract_steam_tags(resolved_appid, lane=lane, timeout=timeout) if resolved_appid else None
        game.steam_tags = tags or []
        if tags:
            logger.info(
                "Extracted %d Steam tags for %s via name-resolved appid %s",
                len(tags), game.name, resolved_appid,
            )

    if game.steam_appid is None:
        logger.debug("Skipping remaining Steam-specific enrichment for %s (no Steam appid)", game.name)
        db.commit()  # persist steam_tags if the name-resolution branch above set it
        return

    # Calculate popularity score (from IGDB rating count as proxy)
    if game.popularity_score is None and game.igdb_rating_count is not None:
        game.popularity_score = calculate_popularity_score(game.igdb_rating_count)
    
    # Calculate sentiment score. Real Steam review data always wins over
    # the IGDB-rating proxy below — checked unconditionally, not gated on
    # review_sentiment_score already being None, since enrich_reviews_task
    # ingests reviews for a game asynchronously and may catch up well
    # after this function first ran (and set the proxy) for it.
    review_counts = real_review_vote_counts(db, game.steam_appid)
    if review_counts is not None:
        real_sentiment = calculate_sentiment_score(*review_counts)
        if real_sentiment is not None:
            game.review_sentiment_score = real_sentiment
    elif game.review_sentiment_score is None and game.igdb_rating is not None:
        # No real reviews ingested yet — IGDB rating as a rough proxy
        # (normalized to -1..1) until enrich_reviews_task reaches this game.
        game.review_sentiment_score = (game.igdb_rating - 50) / 50
    
    db.commit()
