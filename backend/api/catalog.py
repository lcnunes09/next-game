"""
Catalog API endpoints - browse master game database.
"""
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Query, BackgroundTasks
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, joinedload
import platforms
import subscriptions
from config import get_settings
from database import get_db
from api.deps import current_user
from api.igdb import IgdbUnavailable, search_igdb_candidates, fetch_igdb_game, _apply_igdb_match
from models import Game, GamePlatformRef, RecommendationFeedback, SubscriptionCatalogEntry, User, UserGame, UserWishlist
from schemas import UserGameRead, GameRead, UserGameSourceRead
from services import call_policy, enrichment_state
from services.call_policy import HeldBack
from services.game_features import fetch_steam_appdetails
from services.igdb_match import search_term, cover_image_url
from services.rate_limiter import Lane, RateLimitTimeout
from services.redis_client import safe_redis_from_url

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()

#: Wall-clock budget for the whole on-demand enrichment request — this runs
#: inline while a user has a modal open, so it must never hang the page even
#: if every step's interactive-lane wait stacks up worse than expected.
_ENRICH_DEADLINE_SECONDS = 8.0

#: A second, independent line of defense against repeat calls for the same
#: game, on top of each step's own "already tried" marker below — a cheap
#: circuit breaker at the endpoint's front door that doesn't depend on any
#: individual step's bookkeeping being correct. This is what actually caps
#: the damage from a bug like the one that shipped: whatever the cause,
#: no game can be re-enriched more than once every _ENRICH_COOLDOWN_SECONDS,
#: full stop.
_ENRICH_COOLDOWN_SECONDS = 30
_ENRICH_COOLDOWN_KEY = "catalog:enrich:cooldown:{game_id}"


#: At most one reset per game per this many seconds (retry_enrichment below).
_RETRY_LIMIT_SECONDS = 60
_RETRY_LIMIT_KEY = "catalog:retry-enrichment:{game_id}"


def _enrich_recently_attempted(game_id: int) -> bool:
    """
    True if this game was enriched (or attempted) within the last cooldown
    window, across ANY caller/process — backed by Redis so it holds even
    across multiple backend workers, not just within one.

    Fails open (returns False) if Redis is unreachable: the worst case is
    one redundant attempt, not a broken feature, and the shared rate
    limiter (services.rate_limiter) is still the real backstop against
    actual IGDB/HLTB/Steam request volume either way — this is a cheap
    early exit, not the only thing standing between this endpoint and a
    real API.
    """
    client = safe_redis_from_url(settings.redis_url)
    if client is None:
        return False
    key = _ENRICH_COOLDOWN_KEY.format(game_id=game_id)
    # SET ... NX: atomic check-and-set, so two concurrent requests for the
    # same game can't both slip through between a separate GET and SET.
    acquired = client.set(key, "1", nx=True, ex=_ENRICH_COOLDOWN_SECONDS)
    return not acquired


#: Maps the frontend's collapsed filter vocabulary ("gamepass" covers both
#: tiers, matching lib/subscriptions.ts's gameMatchesSubscriptionFilter) to
#: the real SubscriptionCatalogEntry.source values it should query.
_SUBSCRIPTION_FILTER_SOURCES = {
    "gamepass": (subscriptions.GAMEPASS_CONSOLE, subscriptions.GAMEPASS_PC),
    "ps_plus": (subscriptions.PS_PLUS,),
}


@router.get("")
def get_catalog(
    search: str = Query(default="", description="Search query for game name"),
    subscription: Optional[str] = Query(
        default=None, description="Restrict to games in this subscription's catalog: gamepass, ps_plus"
    ),
    limit: int = Query(default=50, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Browse the master game database.

    Games already in the library are *included* rather than filtered out, and
    carry `in_library` plus their real library values. Hiding them made a game
    you own indistinguishable from one the catalog has never heard of: searching
    for it returned nothing at all, which reads as "not in the database".

    subscription=gamepass/ps_plus narrows to games actually in that catalog
    right now (owned or not) — the Library page's Game Pass/PS Plus filter
    tabs use this to show what's playable via the subscription, not just
    the overlap with what's already been played.
    """
    start_time = time.time()

    # Outer join rather than an exclusion, restricted to this user so another
    # account's library can never decide what you see.
    query = (
        db.query(Game, UserGame)
        .outerjoin(
            UserGame,
            and_(UserGame.game_id == Game.id, UserGame.user_id == user.id),
        )
        # sources drive the ownership pills on an owned catalog row —
        # without eager loading, every owned row in the page costs its
        # own extra query for entry.sources below.
        .options(joinedload(UserGame.sources))
    )

    if search.strip():
        query = query.filter(Game.name.ilike(f"%{search.lower()}%"))

    if subscription:
        sources = _SUBSCRIPTION_FILTER_SOURCES.get(subscription)
        if not sources:
            raise HTTPException(status_code=400, detail=f"Unrecognized subscription: {subscription!r}")
        subscribed_game_ids = db.query(SubscriptionCatalogEntry.game_id).filter(
            SubscriptionCatalogEntry.source.in_(sources),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        query = query.filter(Game.id.in_(subscribed_game_ids))

    rows = (
        query
        .order_by(Game.release_year.desc().nullslast(), Game.igdb_rating.desc().nullslast())
        .limit(limit)
        .offset(offset)
        .all()
    )

    # Two extra indexed queries for the whole page rather than per-row — a
    # personal wishlist/subscription list is small, but N+1 here would still
    # cost one query per game shown.
    game_ids = [game.id for game, _ in rows]
    wishlisted_ids = {
        row.game_id for row in (
            db.query(UserWishlist.game_id)
            .filter(UserWishlist.user_id == user.id, UserWishlist.game_id.in_(game_ids))
            .all()
        )
    } if game_ids else set()
    subscription_sources_by_game: dict[int, list[str]] = {}
    if game_ids:
        for entry in (
            db.query(SubscriptionCatalogEntry)
            .filter(
                SubscriptionCatalogEntry.game_id.in_(game_ids),
                or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
            )
            .all()
        ):
            subscription_sources_by_game.setdefault(entry.game_id, []).append(entry.source)

    # Like/dislike given from anywhere (a delivered recommendation, Discover,
    # or straight from browsing here) is the same taste signal either way —
    # recommendation_id is nullable precisely so this isn't a separate table.
    feedback_by_game: dict[int, str] = {}
    if game_ids:
        for row in (
            db.query(RecommendationFeedback.game_id, RecommendationFeedback.feedback_type)
            .filter(
                RecommendationFeedback.user_id == user.id,
                RecommendationFeedback.game_id.in_(game_ids),
                RecommendationFeedback.feedback_type.in_(("like", "dislike")),
                RecommendationFeedback.removed_at.is_(None),
            )
            .all()
        ):
            feedback_by_game[row.game_id] = row.feedback_type

    result = [
        _catalog_entry(
            game, entry, user, game.id in wishlisted_ids, subscription_sources_by_game.get(game.id),
            feedback_by_game.get(game.id),
        )
        for game, entry in rows
    ]

    elapsed = (time.time() - start_time) * 1000  # Convert to ms
    logger.info(
        f"Catalog query completed in {elapsed:.0f}ms: "
        f"search='{search}', limit={limit}, offset={offset}, results={len(result)}"
    )

    return result


def _catalog_entry(
    game: Game,
    entry: UserGame | None,
    user: User,
    is_wishlisted: bool = False,
    subscription_sources: list[str] | None = None,
    feedback_type: str | None = None,
) -> dict:
    """
    One catalog row, shaped like a UserGame for the frontend.

    An owned game reports its real status, playtime and rating; an unowned one
    reports the neutral "catalog" defaults.
    """
    return {
        # 0 rather than None when unowned — the frontend keys on a number here.
        "id": entry.id if entry else 0,
        "user_id": user.id,
        "game_id": game.id,
        "in_library": entry is not None,
        # Independent of in_library — the same catalog game_id can be both
        # owned and wishlisted at once (UserWishlist has no such
        # constraint), so this is its own flag, not derived from ownership.
        "is_wishlisted": is_wishlisted,
        # Independent of ownership too — a game can be on Game Pass whether
        # or not this user has played it; the Library page's subscription
        # filter tabs use this on unowned rows to browse the full catalog.
        "subscription_sources": subscription_sources or None,
        # Independent of ownership and of the like/dislike a delivered
        # recommendation may separately carry — the same feedback row either
        # way, just surfaced here for a game found by browsing the catalog.
        "feedback_type": feedback_type,
        "platforms": entry.platforms if entry else [],
        # Drives the ownership pills in GameDetailModal — without this an
        # owned game opened from the catalog page (rather than /library)
        # showed no pills at all, since this dict is hand-built and not
        # shaped by UserGameRead the way library.py's responses are.
        "sources": (
            [UserGameSourceRead.model_validate(s).model_dump(mode="json") for s in entry.sources]
            if entry else []
        ),
        "steam_appid": game.steam_appid,
        "name": game.name,
        "header_image": game.header_image,
        "playtime_minutes": (entry.playtime_minutes or 0) if entry else 0,
        "status": entry.status if entry else "catalog",
        "status_locked": bool(entry.status_locked) if entry else False,
        "hidden": bool(entry.hidden) if entry else False,
        "is_favorite": bool(entry.is_favorite) if entry else False,
        "personal_rating": entry.personal_rating if entry else None,
        "notes": entry.notes if entry else None,
        "last_played_at": entry.last_played.isoformat() if entry and entry.last_played else None,
        "achievement_count": (entry.achievement_count or 0) if entry else 0,
        "achievement_unlocked": (entry.achievement_unlocked or 0) if entry else 0,
        "achievements_total": (entry.achievement_count or 0) if entry else 0,
        "achievements_unlocked": (entry.achievement_unlocked or 0) if entry else 0,
        "achievements_percentage": _achievement_pct(entry),
        "game": {
            "id": game.id,
            "steam_appid": game.steam_appid,
            "igdb_id": game.igdb_id,
            "name": game.name,
            "description": game.description,
            "header_image": game.header_image,
            "igdb_cover_url": game.igdb_cover_url,
            "igdb_artwork_url": game.igdb_artwork_url,
            "igdb_artwork_width": game.igdb_artwork_width,
            "igdb_artwork_height": game.igdb_artwork_height,
            "genres": game.genres or [],
            "themes": game.themes or [],
            "game_modes": game.game_modes or [],
            "player_perspectives": game.player_perspectives or [],
            "developer": game.developer,
            "publisher": game.publisher,
            "release_year": game.release_year,
            "igdb_rating": game.igdb_rating,
            "igdb_rating_count": game.igdb_rating_count,
            "igdb_aggregated_rating": game.igdb_aggregated_rating,
            "igdb_enriched_at": game.igdb_enriched_at.isoformat() if game.igdb_enriched_at else None,
            "hltb_main": game.hltb_main,
            "hltb_extra": game.hltb_extra,
            "hltb_completionist": game.hltb_completionist,
            "hltb_coop": game.hltb_coop,
            "hltb_listed_no_data": game.hltb_listed_no_data,
            "hltb_enriched_at": game.hltb_enriched_at.isoformat() if game.hltb_enriched_at else None,
            "steam_tags": game.steam_tags,
            "igdb_platforms": game.igdb_platforms,
        },
    }


def _achievement_pct(entry: UserGame | None) -> float:
    if not entry or not entry.achievement_count:
        return 0.0
    return round(100.0 * (entry.achievement_unlocked or 0) / entry.achievement_count, 1)


_STEAM_APP_URL_RE = re.compile(r"store\.steampowered\.com/app/(\d+)")


def parse_steam_appid(text: str) -> Optional[int]:
    """
    A bare appid ("1245620") or a full store page URL — either is fine, since
    "paste a link" is the friendlier ask but a user who already knows the
    number shouldn't have to go find the page just to satisfy this parser.
    """
    text = text.strip()
    if text.isdigit():
        return int(text)
    match = _STEAM_APP_URL_RE.search(text)
    return int(match.group(1)) if match else None


@router.post("/games", response_model=GameRead)
def add_catalog_game(
    steam_url: str = Body(..., embed=True),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Create a catalog entry for a game the search box can't find, identified
    by a pasted Steam store link. The fallback path — search_igdb (below)
    is friendlier for most games, but a Steam link stays useful when IGDB's
    name search ranks the right result poorly, or the game's Steam listing
    is what the user actually has open in front of them. Steam's public
    appdetails endpoint works for any app id regardless of whether the
    current user owns it, unlike the owned-games API used by a real Steam
    sync.

    Idempotent: an appid the catalog already has is simply returned as-is,
    not duplicated. Deliberately does not enrich IGDB/HLTB/tags data here —
    GameDetailModal's own on-demand enrichment effect (POST
    /api/catalog/enrich/{game_id}) already does that the moment this game's
    detail modal opens, so doing it again here would just be a slower,
    duplicate first response for no benefit.
    """
    appid = parse_steam_appid(steam_url)
    if appid is None:
        raise HTTPException(
            status_code=400,
            detail="Couldn't find a Steam app id in that — paste the full store page link.",
        )

    existing = db.query(Game).filter(Game.steam_appid == appid).first()
    if existing is not None:
        return existing

    try:
        details = fetch_steam_appdetails(appid, lane=Lane.INTERACTIVE)
    except RateLimitTimeout:
        raise HTTPException(status_code=503, detail="Steam lookup is busy right now — try again in a moment.")
    if details is None:
        raise HTTPException(
            status_code=400,
            detail="Couldn't find that game on Steam — check the link and try again.",
        )

    game = Game(steam_appid=appid, name=details["name"], header_image=details.get("header_image"))
    db.add(game)
    db.flush()
    db.add(GamePlatformRef(game_id=game.id, platform=platforms.STEAM, platform_game_id=str(appid)))
    db.commit()
    db.refresh(game)
    return game


@router.get("/search-igdb")
async def search_igdb_for_catalog(
    q: str = Query(default="", min_length=2, description="Game name to search IGDB for"),
    user: User = Depends(current_user),
):
    """
    Live IGDB search for "add a game" — replaces having to paste a Steam
    link with typing a name, the friendlier path for the common case (the
    game just isn't in this app's curated catalog import yet) and the only
    real option for a game that hasn't released — IGDB carries announced/
    upcoming titles same as released ones, with no release-date filtering
    anywhere in this query.

    Interactive lane, so this queues ahead of background enrichment jobs
    on the same shared igdb bucket rather than behind them — the whole
    reason that lane distinction exists. A short 5s timeout (well under
    the 30s default) means a rare exhausted-budget moment fails fast with
    a clear 503 instead of leaving a search box spinning.

    Results are unmatched IGDB search hits, not Game rows — nothing is
    written to the database here. Picking one calls
    POST /api/catalog/games/from-igdb to actually create the entry.
    """
    if not q.strip():
        return []
    try:
        candidates = await search_igdb_candidates(
            search_term(q), limit=8, lane=Lane.INTERACTIVE, timeout=5.0, strict=True
        )
    except HeldBack as held:
        raise HTTPException(status_code=503, detail=_held_back_detail("IGDB search", held))
    except RateLimitTimeout:
        raise HTTPException(status_code=503, detail="IGDB search is busy right now — try again in a moment.")
    except IgdbUnavailable:
        # Never fold this into an empty list: the page would say "Nothing
        # found" for a game that exists.
        raise HTTPException(status_code=502, detail="IGDB search is unavailable right now — try again in a moment.")

    results = []
    for c in candidates:
        release_ts = c.get("first_release_date")
        results.append({
            "igdb_id": c.get("id"),
            "name": c.get("name"),
            "cover_image": cover_image_url(c.get("cover")),
            "release_year": datetime.fromtimestamp(release_ts, tz=timezone.utc).year if release_ts else None,
        })
    return results


@router.post("/games/from-igdb", response_model=GameRead)
async def add_catalog_game_from_igdb(
    igdb_id: int = Body(..., embed=True),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Create a catalog entry from a picked search-igdb result — the second
    half of the search flow above. Idempotent by igdb_id, same as
    add_catalog_game is by steam_appid: a game already in the catalog
    (this same igdb_id, or the same title reached separately via Steam and
    already carrying this igdb_id) is returned as-is, not duplicated.

    Deliberately fetches full detail (genres, themes, developer, rating,
    ...) inline rather than deferring to on-open enrichment the way
    add_catalog_game does for Steam: the user picked this game FROM its
    IGDB name/cover/year already, so a second IGDB round trip to fill in
    the rest is small and immediate, versus reusing whatever thin dict
    search-igdb already returned and leaving it looking sparse until the
    modal's own enrichment effect catches up.
    """
    existing = db.query(Game).filter(Game.igdb_id == igdb_id).first()
    if existing is not None:
        return existing

    try:
        igdb_data = await fetch_igdb_game(igdb_id, lane=Lane.INTERACTIVE, timeout=8.0)
    except HeldBack as held:
        raise HTTPException(status_code=503, detail=_held_back_detail("IGDB lookup", held))
    except RateLimitTimeout:
        raise HTTPException(status_code=503, detail="IGDB lookup is busy right now — try again in a moment.")
    except IgdbUnavailable:
        raise HTTPException(status_code=502, detail="IGDB lookup is unavailable right now — try again in a moment.")
    if igdb_data is None:
        raise HTTPException(status_code=404, detail="That game is no longer on IGDB.")

    game = Game(igdb_id=igdb_id, name=igdb_data.get("name") or "Unknown game")
    db.add(game)
    db.flush()
    # Fills in genres/themes/rating/etc and folds this into an existing row
    # instead if igdb_id somehow already belongs to one (see the function's
    # own docstring on why `game` must already be flushed before this call).
    game = _apply_igdb_match(game, db, igdb_data, confidence=1.0, method="manual")
    db.refresh(game)
    return game


def _held_back_detail(what: str, held: HeldBack) -> str:
    """A held-back call is either a short wait or a rest that lasts hours; say which."""
    if held.reason in (call_policy.PAUSED, call_policy.DAILY_CAP, call_policy.BREAKER_OPEN):
        return f"{what} is resting for now to stay within the service's limits — try again later."
    return f"{what} is busy right now — try again in a moment."


def _record_failed_lookup(db: Session, game: Game, source: str, error: Exception) -> str:
    """Count a failed lookup (see services/enrichment_state.py) and name the
    outcome for the response: ``error`` while it will be tried again, ``gave_up``
    once it will not."""
    try:
        return "gave_up" if enrichment_state.record_failure(db, game, source, error) == "gave_up" else "error"
    except Exception:  # noqa: BLE001
        # A game the failure itself removed (a half-done merge) cannot be
        # counted; the response must still go out.
        db.rollback()
        logger.exception("Catalog enrich: could not record the failed %s lookup", source)
        return "error"


@router.post("/retry-enrichment/{game_id}")
def retry_enrichment(
    game_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Start one game's IGDB and HowLongToBeat lookups over: forget earlier
    failures and the wait for the next attempt, and mark both lookups as not
    tried yet. The detail view's Retry button and `next-game data enrichment retry`
    use this. It does not look anything up itself; the caller asks the enrich
    endpoint next (the cooldown that would hold that back is cleared here).
    """
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    client = safe_redis_from_url(settings.redis_url)
    # One reset per game per minute: this clears the lookup cooldown, so
    # without a limit a loop of reset + lookup would only be held back by the
    # shared rate limiter.
    if client is not None and not client.set(_RETRY_LIMIT_KEY.format(game_id=game_id), "1", nx=True, ex=_RETRY_LIMIT_SECONDS):
        raise HTTPException(status_code=429, detail="That game was just reset. Give it a minute.")
    enrichment_state.retry_now(db, game)
    if client is not None:
        client.delete(_ENRICH_COOLDOWN_KEY.format(game_id=game_id))
    db.refresh(game)
    return {"game_id": game_id, "game": GameRead.model_validate(game).model_dump(mode="json")}


@router.post("/enrich/{game_id}")
async def enrich_catalog_game(
    game_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Enrich a game on demand when it's opened — fills in whatever IGDB
    genres/themes, HowLongToBeat times, and community tags are still
    missing, plus the Steam appid backfill this endpoint already did.

    Uses the interactive lane on every external call, so this queues ahead
    of whatever the background batch jobs are doing on the same shared
    buckets — usually near-instant. Bounded by `_ENRICH_DEADLINE_SECONDS`
    overall: this runs inline while a user has a modal open, so it must
    never hang the page even under a worse-than-expected rate-limit wait.
    Each step is independently best-effort — a RateLimitTimeout or any
    other failure on one step doesn't block the rest, and the response
    always reflects whatever did get filled in this call.
    """
    game = db.query(Game).filter(Game.id == game_id).first()

    if _enrich_recently_attempted(game_id):
        # The open detail view still needs the game as it is now: without it
        # nothing on screen can settle while the cooldown runs.
        return {
            "status": "cooldown",
            "game_id": game_id,
            "game": GameRead.model_validate(game).model_dump(mode="json") if game else None,
        }

    if not game:
        return {"status": "not_found", "game_id": game_id}

    deadline = time.monotonic() + _ENRICH_DEADLINE_SECONDS

    def _remaining() -> float:
        return max(0.0, deadline - time.monotonic())

    # Each step reports one of: "skipped" (already had this data before this
    # call), "matched"/"no_match" (attempted this call, ran cleanly either
    # way), "rate_limited" or "error" (attempted this call, did not
    # complete — safe to retry later). A plain enriched/not-enriched
    # boolean can't tell a caller "genuinely nothing on IGDB/HLTB for this
    # game" apart from "already had the data" or "didn't get to try" — the
    # frontend needs that distinction to show the right message (a toast
    # for a real IGDB miss vs. silence for a game that's simply unchanged).
    steam_status = "skipped"
    igdb_status = "skipped"
    hltb_status = "skipped"
    tags_status = "skipped"

    # 1. Fetch Steam appid from IGDB if missing — gated on its own "checked"
    # marker, not just steam_appid being absent. A game IGDB has no Steam
    # listing for never gets a steam_appid, so gating on that alone retried
    # this lookup forever (see steam_appid_checked_at's docstring on the
    # Game model for the production incident this fixes: 2,000+ real IGDB
    # requests for one game that could never resolve).
    if (
        not game.steam_appid
        and game.igdb_id
        and game.steam_appid_checked_at is None
        and _remaining() > 0
    ):
        try:
            from api.igdb import igdb_query
            from services.igdb_catalog import _extract_steam_appid
            # external_game_source, not the deprecated `category` field —
            # see _extract_steam_appid's docstring (services/igdb_catalog.py).
            query = f"fields external_games.uid,external_games.external_game_source; where id = {game.igdb_id};"
            results = await igdb_query("games", query, lane=Lane.INTERACTIVE, timeout=_remaining())

            steam_appid = _extract_steam_appid(results[0]) if results else None
            if steam_appid:
                game.steam_appid = steam_appid
                steam_status = "matched"
                logger.info("Catalog enrich: Steam appid %s for game_id=%s (%s)", steam_appid, game_id, game.name)
            else:
                steam_status = "no_match"
            # Stamped whether or not a match was found — same "attempted
            # once, don't retry" rule every other step below follows. NOT
            # stamped on RateLimitTimeout (never got to try) or any other
            # exception (a transient failure, worth retrying later) — both
            # skip past this line via the except clauses.
            game.steam_appid_checked_at = datetime.now(timezone.utc)
            db.commit()
        except RateLimitTimeout:
            steam_status = "rate_limited"
            logger.info("Catalog enrich: Steam appid backfill skipped for game_id=%s — rate limit budget exhausted", game_id)
        except Exception as e:
            steam_status = "error"
            logger.error("Catalog enrich: Steam appid backfill failed for game_id=%s: %s", game_id, e)

    # 2. Enrich IGDB genres/themes/developer/etc if missing, or re-check a
    # confidently-matched game whose data is old enough that IGDB's own
    # entry may have been edited/expanded since (see refresh_stale_igdb_
    # metadata_task, tasks/sync_tasks.py, for the equivalent weekly sweep —
    # this is the same staleness rule applied inline for a game a user is
    # looking at right now, instead of waiting for that job's own schedule).
    # A "none"/never-matched game is deliberately NOT re-tried here — that's
    # recheck_unmatched_task's own scope, not this endpoint's.
    from tasks.sync_tasks import IGDB_METADATA_STALENESS_DAYS
    # igdb_enriched_at is a naive DateTime column (models.py) — comparing it
    # directly against an aware datetime.now(timezone.utc) raises in Python
    # even though the value itself is always written as UTC, so the cutoff
    # is stripped to naive here to match.
    staleness_cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=IGDB_METADATA_STALENESS_DAYS)
    is_stale = (
        game.igdb_enriched_at is not None
        and game.igdb_match_method not in (None, "none")
        and game.igdb_enriched_at < staleness_cutoff
    )
    igdb_due = enrichment_state.is_due(game, "igdb")
    if (game.igdb_enriched_at is None or is_stale) and not igdb_due:
        igdb_status = "retry_later"
    if (game.igdb_enriched_at is None or is_stale) and igdb_due and _remaining() > 0:
        try:
            from api.igdb import enrich_game
            matched = await enrich_game(game, db, lane=Lane.INTERACTIVE, timeout=_remaining())
            igdb_status = "matched" if matched else "no_match"
            if matched:
                # enrich_game can return a *different* row than `game` — a
                # confident match can turn up an igdb_id another existing
                # row already holds, which merges the two and deletes this
                # one (see enrich_game's own docstring). Every step after
                # this must keep working with whichever row actually
                # survived, or the response serializes a deleted row.
                game = matched
        except RateLimitTimeout:
            igdb_status = "rate_limited"
            logger.info("Catalog enrich: IGDB enrichment skipped for game_id=%s — rate limit budget exhausted", game_id)
        except Exception as e:
            db.rollback()
            igdb_status = _record_failed_lookup(db, game, "igdb", e)
            logger.error("Catalog enrich: IGDB enrichment failed for game_id=%s: %s", game_id, type(e).__name__)

    # 3. Enrich HLTB if missing
    hltb_due = enrichment_state.is_due(game, "hltb")
    if not game.hltb_enriched_at and not hltb_due:
        hltb_status = "retry_later"
    if not game.hltb_enriched_at and hltb_due and _remaining() > 0:
        try:
            from api.hltb import enrich_game_hltb
            matched = await enrich_game_hltb(game, db, lane=Lane.INTERACTIVE, timeout=_remaining())
            if matched:
                hltb_status = "matched"
            elif game.hltb_listed_no_data:
                hltb_status = "listed_no_data"
            else:
                hltb_status = "no_match"
        except RateLimitTimeout:
            hltb_status = "rate_limited"
            logger.info("Catalog enrich: HLTB enrichment skipped for game_id=%s — rate limit budget exhausted", game_id)
        except Exception as e:
            db.rollback()
            hltb_status = _record_failed_lookup(db, game, "hltb", e)
            logger.error("Catalog enrich: HLTB enrichment failed for game_id=%s: %s", game_id, type(e).__name__)

    # 4. Enrich real Steam community tags if missing. enrich_game_features is
    # sync (blocking HTTP calls) — run off the event loop so it doesn't
    # stall every other request while it waits on the rate limiter or does I/O.
    if game.steam_tags is None and _remaining() > 0:
        try:
            from services.game_features import enrich_game_features
            await run_in_threadpool(
                enrich_game_features, game, db, lane=Lane.INTERACTIVE, timeout=_remaining()
            )
            tags_status = "matched" if game.steam_tags else "no_match"
        except RateLimitTimeout:
            tags_status = "rate_limited"
            logger.info("Catalog enrich: Steam tags enrichment skipped for game_id=%s — rate limit budget exhausted", game_id)
        except Exception as e:
            tags_status = "error"
            logger.error("Catalog enrich: Steam tags enrichment failed for game_id=%s: %s", game_id, e)

    db.refresh(game)
    any_matched = "matched" in (steam_status, igdb_status, hltb_status, tags_status)
    return {
        "status": "enriched" if any_matched else "already_enriched",
        "game_id": game_id,
        "steam_appid_status": steam_status,
        "igdb_status": igdb_status,
        "hltb_status": hltb_status,
        "tags_status": tags_status,
        "steam_appid": game.steam_appid,
        "game": GameRead.model_validate(game).model_dump(mode="json"),
    }


@router.post("/recheck-hltb/{game_id}")
async def recheck_hltb(
    game_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Force a fresh HowLongToBeat lookup for one game, ignoring whatever
    `hltb_enriched_at` already says. The manual escape hatch for "Not found
    on HowLongToBeat" in the game modal — a past search failure could have
    been wrongly recorded as a genuine miss (see fetch_hltb_times's history),
    or HLTB could simply have added the game since the last check. Interactive
    lane: a human is waiting on this one result, same priority as opening the
    game in the first place.
    """
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        return {"status": "not_found", "game_id": game_id}

    from api.hltb import enrich_game_hltb
    try:
        matched = await enrich_game_hltb(game, db, lane=Lane.INTERACTIVE, timeout=15.0)
        if matched:
            hltb_status = "matched"
        elif game.hltb_listed_no_data:
            # A confident title match with nothing submitted yet is a real,
            # distinct outcome from no match at all — see hltb_listed_no_data's
            # own docstring on the Game model. Reporting it as "no_match"
            # told the user Recheck found nothing, when HLTB actually does
            # have the game listed.
            hltb_status = "listed_no_data"
        else:
            hltb_status = "no_match"
    except RateLimitTimeout:
        hltb_status = "rate_limited"

    db.refresh(game)
    return {
        "status": hltb_status,
        "game_id": game_id,
        "game": GameRead.model_validate(game).model_dump(mode="json"),
    }


@router.post("/manual-hltb-match/{game_id}")
async def manual_hltb_match(
    game_id: int,
    url: str = Body(..., embed=True),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Apply a howlongtobeat.com/game/<id> link a human found themselves —
    the escape hatch for a game the automatic search/scoring can't place
    safely, most often a genuine alternate title HLTB uses (see
    apply_manual_hltb_match's own docstring for the real case that
    prompted this: "Sword and Fairy 7", listed on HLTB as "Sword and
    Fairy: Together Forever").
    """
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    from api.hltb import apply_manual_hltb_match, HltbUnavailable, HltbUrlError
    try:
        game = await apply_manual_hltb_match(game, db, url)
    except HltbUrlError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HeldBack as held:
        raise HTTPException(status_code=503, detail=_held_back_detail("HowLongToBeat", held))
    except RateLimitTimeout:
        raise HTTPException(status_code=503, detail="HowLongToBeat is busy right now — try again in a moment.")
    except HltbUnavailable:
        raise HTTPException(status_code=502, detail="HowLongToBeat is unavailable right now — try again in a moment.")
    return {"game": GameRead.model_validate(game).model_dump(mode="json")}


@router.post("/recheck-igdb/{game_id}")
async def recheck_igdb(
    game_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """
    Force a fresh IGDB match for one game, ignoring whatever
    `igdb_enriched_at` already says. The manual escape hatch for a *wrong*
    match — recheck_unmatched_task deliberately never re-verifies an
    existing match (see its own docstring: "re-verifying an existing fuzzy
    IGDB match... is a different, riskier operation"), so a game matched to
    the wrong IGDB entry never gets revisited automatically. Confirmed
    live: "NieR:Automata™" was matched via steam_appid to IGDB id 391942,
    "Untitled NieR:Automata Project" — a placeholder entry with no rating
    data — while IGDB's own external_games mapping for that Steam appid
    now correctly points to the real "NieR: Automata" entry (IGDB's
    community-editable data evidently changed after this game was first
    matched). Interactive lane: a human is waiting on this one result.
    """
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        return {"status": "not_found", "game_id": game_id}

    from api.igdb import enrich_game
    try:
        matched = await enrich_game(game, db, lane=Lane.INTERACTIVE, timeout=15.0)
        igdb_status = "matched" if matched else "no_match"
        if matched:
            # enrich_game can return a *different* row than `game` when the
            # fix involves merging into an existing duplicate (see its own
            # docstring) — the response below must serialize whichever row
            # actually survived, not the one that may have just been deleted.
            game = matched
    except RateLimitTimeout:
        igdb_status = "rate_limited"

    db.refresh(game)
    return {
        "status": igdb_status,
        "game_id": game_id,
        "game": GameRead.model_validate(game).model_dump(mode="json"),
    }
