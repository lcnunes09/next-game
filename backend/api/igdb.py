"""
IGDB API client (Twitch Developer).
Enriches games with genres, modes, developer, rating, themes.
"""
import asyncio
import re
import time
import httpx
import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from typing import Optional

from database import get_db
import logging

from models import Game, User, UserGame
from services import enrichment_state, game_merge, igdb_match, library_cache
from services import call_guard, call_policy, http_identity
from services.rate_limiter import acquire_async, Lane, RateLimitTimeout

logger = logging.getLogger(__name__)
from config import get_settings

router = APIRouter()
settings = get_settings()

IGDB_TOKEN_URL = "https://id.twitch.tv/oauth2/token"
IGDB_API_BASE = "https://api.igdb.com/v4"

_token_cache: dict = {"token": None, "expires_at": 0}


async def get_igdb_token() -> str:
    if _token_cache["token"] and time.time() < _token_cache["expires_at"]:
        return _token_cache["token"]

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            IGDB_TOKEN_URL,
            headers=http_identity.headers(),
            params={
                "client_id": settings.igdb_client_id,
                "client_secret": settings.igdb_client_secret,
                "grant_type": "client_credentials",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    _token_cache["token"] = data["access_token"]
    _token_cache["expires_at"] = time.time() + data["expires_in"] - 60
    return _token_cache["token"]


class IgdbUnavailable(Exception):
    """IGDB could not answer (auth, rate limit, outage, network) — as opposed
    to answering "no matches". Only raised by callers that opt in with
    ``strict=True``; see ``igdb_query``."""


_sleep = asyncio.sleep


async def _post(endpoint: str, query: str, headers: dict, lane: Lane, timeout: float) -> httpx.Response:
    """One IGDB request under the shared call rules.

    The igdb bucket still paces it and keeps room for a person waiting; the shared guard
    adds the per-run and per-day caps, Retry-After, backoff, rests and the breaker. A 401 is
    returned (not raised) so the caller can replace the token. Raises `CallBlocked` or
    `CallFailed`; a person waiting gets one attempt.
    """

    async def request() -> httpx.Response:
        async with httpx.AsyncClient(timeout=15) as client:
            return await client.post(f"{IGDB_API_BASE}/{endpoint}", headers=headers, content=query)

    return await call_guard.guarded_call_async(
        settings.redis_url,
        call_policy.run_budget(settings.redis_url, "igdb"),
        request,
        auth_statuses=(),
        retry_on=(httpx.TransportError,),
        sleep=_sleep,
        pace=lambda: acquire_async(settings.redis_url, "igdb", lane=lane, timeout=timeout),
        attempts=1 if lane is Lane.INTERACTIVE else None,
    )


async def igdb_query(
    endpoint: str,
    query: str,
    *,
    lane: Lane = Lane.BACKGROUND,
    timeout: float = 30.0,
    strict: bool = False,
) -> list[dict]:
    """
    The single function every real IGDB HTTP call passes through — confirmed
    from every call site in this module and `igdb_catalog.py`. Throttling
    here, not at each higher-level caller, means one `acquire_async` covers
    all of them regardless of how many IGDB requests a caller's own logic
    turns out to make.

    A 401 means the cached token was revoked before its stated expiry, so it
    is dropped and the request retried once with a fresh one.

    Any other failure returns `[]` by default, which keeps background jobs
    (enrichment, sync matching) moving past one bad lookup. That makes a
    failure indistinguishable from "no matches", so a caller that shows the
    result to a person passes ``strict=True`` and gets ``IgdbUnavailable``
    instead.
    """
    for attempt in range(2):
        try:
            token = await get_igdb_token()
            headers = {
                "Client-ID": settings.igdb_client_id,
                "Authorization": f"Bearer {token}",
                "Content-Type": "text/plain",
                **http_identity.headers(),
            }
            resp = await _post(endpoint, query, headers, lane, timeout)
        except call_policy.CallBlocked as blocked:
            raise call_policy.HeldBack(blocked) from None
        except call_guard.CallFailed as failed:
            status = f"HTTP {failed.status}" if failed.status else failed.kind
            raise IgdbUnavailable(f"IGDB request failed ({status})") from None
        except httpx.HTTPError as exc:
            # Token endpoint or IGDB unreachable / refused. Non-strict callers
            # keep the old behaviour (the error propagates, so enrichment
            # records a failure and backs off rather than stamping "no match").
            if not strict:
                raise
            # Never put str(exc) in the message: httpx includes the request
            # URL, and the token request carries the client secret in it.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            reason = f"HTTP {status}" if status else type(exc).__name__
            raise IgdbUnavailable(f"IGDB request failed ({reason})") from None

        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 401 and attempt == 0:
            logger.warning("IGDB rejected the cached token; fetching a new one")
            _token_cache["token"] = None
            continue
        logger.warning("IGDB %s query failed with HTTP %s", endpoint, resp.status_code)
        if strict:
            raise IgdbUnavailable(f"IGDB answered HTTP {resp.status_code}")
        return []
    return []  # pragma: no cover - the loop always returns or continues once


async def find_igdb_id_by_steam(
    steam_appid: int, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> Optional[int]:
    """
    Look up IGDB game ID via Steam external_games mapping.

    Filters on external_game_source, not the deprecated (and no longer
    populated at all) `category` field — that bug meant this exact-match
    lookup silently never matched anything for any game, and every
    Steam-linked title in the app fell back to fuzzy name matching, which
    is how "Stray" ended up matched to the unrelated "Stray Cat".
    external_game_source id 1 = Steam, confirmed via IGDB's
    external_game_sources lookup endpoint.
    """
    results = await igdb_query(
        "external_games",
        f"fields game,uid,external_game_source; where uid = \"{steam_appid}\" & external_game_source = 1; limit 1;",
        lane=lane, timeout=timeout,
    )
    if results:
        return results[0].get("game")
    return None


#: Shared by every query that fetches full game detail — by id, by slug, or
#: as search candidates — so the three stay in sync instead of drifting.
_GAME_DETAIL_FIELDS = """
  id, name, summary, cover.url,
  artworks.url, artworks.width, artworks.height,
  genres.name,
  themes.name,
  game_modes.name,
  player_perspectives.name,
  platforms.name,
  involved_companies.company.name,
  involved_companies.developer,
  involved_companies.publisher,
  rating,
  rating_count,
  aggregated_rating,
  first_release_date,
  status,
  category,
  age_ratings.rating,
  version_parent,
  dlcs,
  expansions
"""


async def fetch_igdb_game(
    igdb_id: int, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> Optional[dict]:
    results = await igdb_query(
        "games",
        f"""
        fields {_GAME_DETAIL_FIELDS};
        where id = {igdb_id};
        limit 1;
        """,
        lane=lane, timeout=timeout,
    )
    return results[0] if results else None


async def fetch_igdb_game_by_slug(
    slug: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0
) -> Optional[dict]:
    """
    Look up a game by its igdb.com URL slug — "stray" for
    https://www.igdb.com/games/stray. The manual-match path: a human found
    the real page themselves after automatic search/scoring came up short,
    so this trusts the slug directly rather than re-running best_match().
    """
    results = await igdb_query(
        "games",
        f"""
        fields {_GAME_DETAIL_FIELDS};
        where slug = "{slug}";
        limit 1;
        """,
        lane=lane, timeout=timeout,
    )
    return results[0] if results else None


async def search_igdb_candidates(
    name: str,
    limit: int = 20,
    *,
    lane: Lane = Lane.BACKGROUND,
    timeout: float = 30.0,
    strict: bool = False,
) -> list[dict]:
    """
    IGDB's own search ranking does not prioritize an exact title match — for
    "Stray", the real game (a well-known, popular title) placed 9th, behind
    eight loosely-related "Stray ___" results. The old default limit=8 cut
    the list off right before it, so best_match() never saw the actual
    match at all and fell back to a weaker fuzzy one. Raising this costs
    nothing extra in requests (one query either way, just a larger `limit`
    in the same call) — only more rows in the same response for best_match
    to score.
    """
    escaped = igdb_match.search_term(name)
    results = await igdb_query(
        "games",
        f"""
        search "{escaped}";
        fields {_GAME_DETAIL_FIELDS};
        limit {limit};
        """,
        lane=lane, timeout=timeout, strict=strict,
    )
    if results:
        return results

    # IGDB's `search` operator requires each word to be reasonably complete —
    # "Star Wars Zero Compa" (a real in-progress keystroke, one letter short
    # of "Company") returns nothing, even though "Star Wars Zero Company" and
    # even bare "Star Wars Zero" both match correctly. `where name ~ *"..."*`
    # is a substring/wildcard filter IGDB also supports — no relevance
    # ranking of its own (hence the popularity sort), but a real hit here
    # beats zero hits from `search` on a mid-word query.
    return await igdb_query(
        "games",
        f"""
        where name ~ *"{escaped}"*;
        fields {_GAME_DETAIL_FIELDS};
        sort total_rating_count desc;
        limit {limit};
        """,
        lane=lane, timeout=timeout, strict=strict,
    ) or []


def parse_igdb_data(igdb_data: dict) -> dict:
    genres = [g["name"] for g in igdb_data.get("genres") or []]
    themes = [t["name"] for t in igdb_data.get("themes") or []]
    game_modes = [m["name"] for m in igdb_data.get("game_modes") or []]
    perspectives = [p["name"] for p in igdb_data.get("player_perspectives") or []]
    platform_names = [p["name"] for p in igdb_data.get("platforms") or []]

    developer = None
    publisher = None
    for company in igdb_data.get("involved_companies") or []:
        if company.get("developer") and not developer:
            developer = company.get("company", {}).get("name")
        if company.get("publisher") and not publisher:
            publisher = company.get("company", {}).get("name")

    release_ts = igdb_data.get("first_release_date")
    release_year = None
    if release_ts:
        release_year = datetime.fromtimestamp(release_ts, tz=timezone.utc).year

    # Extract age ratings
    age_ratings = []
    for rating in igdb_data.get("age_ratings") or []:
        if isinstance(rating, dict) and rating.get("rating"):
            age_ratings.append(rating["rating"])
        elif isinstance(rating, int):
            age_ratings.append(rating)

    return {
        "igdb_id": igdb_data.get("id"),
        "description": igdb_data.get("summary"),
        # IGDB's portrait cover — its own field (igdb_cover_url), never
        # header_image. header_image is populated only by genuinely
        # landscape sources (Steam's own header banner, a platform tile as
        # a gap-filler) — see _apply_igdb_match below. A regression
        # happened when this data briefly lived in header_image:
        # every landscape consumer (DiscoverCard, GameDetailModal)
        # force-cropped it, while GameCard's portrait grid — which actually
        # needs a portrait image — was left with nothing once that got
        # fixed. Landscape artwork comes from igdb_artwork_url, sourced
        # from IGDB's separate `artworks` field instead.
        "igdb_cover_url": igdb_match.cover_image_url(igdb_data.get("cover")),
        **igdb_match.artwork_fields(igdb_data.get("artworks")),
        "genres": genres,
        "themes": themes,
        "game_modes": game_modes,
        "player_perspectives": perspectives,
        "igdb_platforms": platform_names,
        "developer": developer,
        "publisher": publisher,
        "release_year": release_year,
        "igdb_rating": igdb_data.get("rating"),
        "igdb_rating_count": igdb_data.get("rating_count"),
        "igdb_aggregated_rating": igdb_data.get("aggregated_rating"),
        "igdb_status": igdb_data.get("status"),
        "category": igdb_data.get("category"),
        "age_ratings": age_ratings if age_ratings else None,
        "igdb_version_parent": igdb_data.get("version_parent"),
        # dlcs/expansions are two separate IGDB relation fields for the same
        # underlying "content that extends this game" concept — combined
        # into one column since nothing in this app needs to distinguish
        # them, only "does DLC-shaped content exist at all".
        "igdb_dlc_ids": (igdb_data.get("dlcs") or []) + (igdb_data.get("expansions") or []) or None,
    }


def _find_edition_relative(db: Session, game: Game, igdb_data: dict) -> Optional[tuple[Game, Game]]:
    """
    (loser, winner) for a base game and one of its editions, found through
    IGDB's own `version_parent` relationship rather than an equal `igdb_id`.

    A platform sync has no notion of "edition" — it reports whatever name
    the store lists, which for many platforms is the base game even when
    what was actually bought (and is sitting in the library, added by hand)
    is a specific edition. IGDB itself resolves the synced row to the base
    game's own, genuinely different id, so an exact-igdb_id lookup finds
    nothing and a second row for the same real purchase survives forever.
    `version_parent` is the one signal that still ties them together.

    The edition always wins the merge: it is strictly more specific than
    the base game it (or the sync) resolved to, and is normally the row a
    person picked for themselves, while the base row exists only because a
    sync had nothing more precise to go on.
    """
    new_id = igdb_data.get("id")
    new_parent = igdb_data.get("version_parent")

    if new_parent:
        base = db.query(Game).filter(Game.igdb_id == new_parent, Game.id != game.id).first()
        if base is not None:
            return base, game

    if new_id:
        edition = (
            db.query(Game)
            .filter(Game.igdb_version_parent == new_id, Game.id != game.id)
            .first()
        )
        if edition is not None:
            return game, edition

    return None


def _apply_igdb_match(game: Game, db: Session, igdb_data: dict, confidence: float, method: str) -> Game:
    """
    Fold a resolved IGDB record into `game` and commit. Shared by the
    automatic path (`enrich_game`, once it has a confident `best_match()`
    result) and the manual one (a user pasting the real igdb.com link for a
    game automatic matching couldn't place) — both need the same "don't
    overwrite good data with a gap, don't merge across two Steam purchases
    that only look identical" rules, applied identically either way.
    """
    game.igdb_match_confidence = confidence
    game.igdb_match_method = method
    original = game

    # The match may point at a game we already hold — an Xbox title that is
    # also sitting in the discover catalog, or a different edition of a game
    # already owned under a separate listing (see _find_edition_relative).
    # Two rows for one game means the catalog keeps offering you something
    # you own, so fold them together.
    existing = (
        db.query(Game)
        .filter(Game.igdb_id == igdb_data.get("id"), Game.id != game.id)
        .first()
        if igdb_data.get("id")
        else None
    )
    via_exact_id = existing is not None
    if existing is not None:
        loser, winner = game, existing
    else:
        loser, winner = _find_edition_relative(db, game, igdb_data) or (None, None)

    # ...unless the platform says they are two games. Merging then deletes a
    # library entry for something you own, which is worse than holding a
    # duplicate: "Ori and the Blind Forest" and its Definitive Edition are two
    # Steam purchases whose names are identical once edition noise is stripped.
    blocked = game_merge.conflicts(db, loser=loser, winner=winner) if winner is not None else None
    merged = False

    if winner is not None and blocked is None:
        logger.info(
            "IGDB: %r already exists as game %s — merging", original.name, winner.id
        )
        merge_owner_ids = {
            uid
            for (uid,) in db.query(UserGame.user_id)
            .filter(UserGame.game_id.in_([loser.id, winner.id]))
            .distinct()
        }
        if merge_owner_ids:
            owners = (
                db.query(User.id, User.merge_history_retention_days)
                .filter(User.id.in_(merge_owner_ids))
                .all()
            )
            game, _ = game_merge.merge_and_record_for_users(
                db,
                {uid: days for uid, days in owners},
                loser=loser,
                winner=winner,
                merge_source="auto",
            )
        else:
            game = game_merge.merge(db, loser=loser, winner=winner)
        merged = True

    parsed = parse_igdb_data(igdb_data)
    if blocked is not None:
        logger.warning(
            "IGDB: %r matches game %s but %s — keeping both, metadata only",
            original.name, winner.id, blocked,
        )
        # The id belongs to the row that already holds it; taking it here would
        # violate the unique index and lose the whole batch to a poisoned
        # session. The descriptive metadata is still worth having.
        parsed.pop("igdb_id", None)
        method = "conflict"
        game.igdb_match_method = method

    # This record describes `original`'s own IGDB identity. When the merge
    # kept the OTHER, pre-existing row as the survivor because it is a more
    # specific edition (winner is not original, and it wasn't the exact-id
    # case where that other row's id is this very record's id anyway),
    # applying it here would overwrite that row's own real metadata with a
    # description of the coarser game it was resolved from.
    if winner is None or winner is original or via_exact_id or blocked is not None:
        for key, value in parsed.items():
            # Never overwrite good data with nothing: a fuzzy match that omits
            # genres should not strip the ones the platform supplied.
            if value or getattr(game, key, None) in (None, [], ""):
                setattr(game, key, value)
    game.igdb_enriched_at = datetime.now(timezone.utc)
    enrichment_state.record_success(game, "igdb")
    owner_ids = (
        [uid for (uid,) in db.query(UserGame.user_id).filter(UserGame.game_id == game.id)]
        if merged
        else []
    )
    db.commit()
    if owner_ids:
        # A merge re-points or folds the owners' library entries, so their
        # cached Stats and recommendation lanes describe the pre-merge library.
        # Cleared after the commit so a rebuild can't read the old rows.
        library_cache.library_changed_for_users(owner_ids)
    logger.info("IGDB: matched %r via %s (%.2f)", game.name, method, confidence)
    return game


class IgdbUrlError(ValueError):
    """A pasted URL wasn't a resolvable igdb.com/games/<slug> link, or the
    slug doesn't resolve to a real IGDB game."""


#: "https://www.igdb.com/games/stray" -> "stray". Ignores anything after the
#: slug segment ("/games/stray/screenshots", a trailing "?utm=..."), and
#: anything before it (www., a locale prefix).
_IGDB_SLUG_RE = re.compile(r"igdb\.com/games/([a-z0-9][a-z0-9\-]*)", re.IGNORECASE)


def parse_igdb_slug(url: str) -> Optional[str]:
    match = _IGDB_SLUG_RE.search((url or "").strip())
    return match.group(1).lower() if match else None


async def apply_manual_igdb_match(
    game: Game, db: Session, url: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0
) -> Game:
    """
    A human found the real IGDB page themselves — the fallback for a game
    `enrich_game`'s automatic search/scoring couldn't place with confidence.
    Skips `best_match()` entirely and trusts the pasted link at full
    confidence, the same trust level as an exact Steam-appid hit.
    """
    slug = parse_igdb_slug(url)
    if not slug:
        raise IgdbUrlError(f"That doesn't look like an igdb.com/games/... link: {url!r}")
    igdb_data = await fetch_igdb_game_by_slug(slug, lane=lane, timeout=timeout)
    if not igdb_data:
        raise IgdbUrlError(f"No IGDB game found for {slug!r}")
    return _apply_igdb_match(game, db, igdb_data, confidence=1.0, method="manual")


async def enrich_game(
    game: Game, db: Session, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> Optional[Game]:
    """
    Fetch IGDB data for a game and save it. Returns the enriched Game on a
    confident match, None when nothing confident enough was found.

    The returned Game is not always the `game` passed in: a confident match
    can turn up an igdb_id a DIFFERENT existing row already holds (two Steam
    purchases of the same title, or a stale duplicate left over from an
    earlier matching pass) — _apply_igdb_match() merges them via
    services.game_merge, and `game`'s own row is deleted. A caller that
    keeps using its original `game` reference instead of this return value
    is operating on a row that may no longer exist — a Recheck-match
    request for a wrongly-matched game can correctly find and merge the
    right row, but a caller serializing its stale `game` reference back
    to the client would silently make the fix invisible.

    A Steam app id is an exact lookup. Without one — an Xbox title, say — the
    only handle is the name, so candidates are scored and a weak best match is
    refused. An unmatched game keeps the metadata it already has, which for an
    Xbox title means the genres Xbox itself supplied: coarser than IGDB's, but
    correct, and enough to keep it out of the catalog cleanup.

    Raises `RateLimitTimeout` (does not catch it) when no IGDB budget frees
    up in time — callers that loop over many games should catch it and stop
    the loop rather than counting it as a per-game failure, since every
    remaining game would fail identically.
    """
    igdb_data = None
    confidence = 0.0
    method = "none"

    if game.steam_appid:
        igdb_id = await find_igdb_id_by_steam(game.steam_appid, lane=lane, timeout=timeout)
        if igdb_id:
            igdb_data = await fetch_igdb_game(igdb_id, lane=lane, timeout=timeout)
            if igdb_data:
                confidence, method = 1.0, "steam_appid"

    if igdb_data is None:
        candidates = await search_igdb_candidates(game.name, lane=lane, timeout=timeout)
        igdb_data, confidence, method = igdb_match.best_match(
            game.name, candidates, release_year=game.release_year
        )

    if not igdb_data:
        # Stamped as attempted either way, so the task does not retry it every
        # hour; the method records that nothing was confident enough.
        game.igdb_match_confidence = confidence
        game.igdb_match_method = method
        game.igdb_enriched_at = datetime.now(timezone.utc)
        enrichment_state.record_success(game, "igdb")
        db.commit()
        logger.info(
            "IGDB: no confident match for %r (best %.2f)", game.name, confidence
        )
        return None

    return _apply_igdb_match(game, db, igdb_data, confidence, method)


@router.post("/enrich/{steam_appid}")
async def enrich_game_endpoint(steam_appid: int, db: Session = Depends(get_db)):
    game = db.query(Game).filter(Game.steam_appid == steam_appid).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    matched = await enrich_game(game, db)
    return {"success": matched is not None, "game_id": game.id, "steam_appid": steam_appid}


@router.post("/enrich-all")
async def enrich_all_games(db: Session = Depends(get_db)):
    """Enrich all un-enriched games. Called by Celery task."""
    games = db.query(Game).filter(Game.igdb_enriched_at.is_(None)).limit(50).all()
    results = []
    for game in games:
        try:
            matched = await enrich_game(game, db, lane=Lane.BACKGROUND)
        except RateLimitTimeout:
            logger.info("IGDB /enrich-all stopping early — rate limit budget exhausted (%d/%d processed)",
                        len(results), len(games))
            break
        results.append({"appid": game.steam_appid, "success": matched is not None})
    return {"enriched": len(results), "results": results}
