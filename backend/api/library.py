import logging
import time
import httpx
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query, BackgroundTasks
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer, joinedload
from typing import Optional

from database import get_db
from api.deps import current_steam_id, current_user
import platforms
from services import sync_messages, sync_state, sync_status
from models import User, UserGame, UserGameSource, Game, GamePlatformRef, MergeHistory, SubscriptionCatalogEntry
from schemas import (
    GamePlatformRefRead,
    LibraryMergeRequest,
    LibraryMergeResponse,
    MergeHistoryRead,
    UndoMergeResponse,
    UnlinkPlatformRefResponse,
    UserGameRead,
    UserGameUpdate,
    VALID_STATUSES,
    VALID_TROPHY_HUNT_GOALS,
)
from services import activity, library_rollup
from services.library_rollup import compute_auto_status

router = APIRouter()
logger = logging.getLogger(__name__)

def _ensure_aware_utc(dt: datetime) -> datetime:
    return sync_state.ensure_aware_utc(dt)


def _base_library_query(user: User, db: Session, include_hidden: bool = False):
    q = (
        db.query(UserGame)
        # sources drive the platform badges; without eager loading each card
        # costs its own query. The game's embedding vector (about 1.5 KB) and
        # artwork candidate list are never part of UserGameRead, yet were read
        # and decoded for every row of every library request.
        .options(
            joinedload(UserGame.game).options(
                defer(Game.metadata_embedding),
                defer(Game.igdb_artwork_candidates),
            ),
            joinedload(UserGame.sources),
        )
        .filter(UserGame.user_id == user.id)
    )
    if not include_hidden:
        q = q.filter(UserGame.hidden.is_(False))
    return q


def _attach_subscription_sources(db: Session, user: User, games: list[UserGame]) -> None:
    """Which subscription catalogs each of these owned games also happens to
    be in right now — informational, ownership already stands on its own.
    Same batched shape as recommendations.py uses for Discover/Continue-playing.
    Sets a transient (non-mapped) attribute; UserGameRead reads it via
    from_attributes."""
    game_ids = [ug.game_id for ug in games]
    if not game_ids:
        return
    by_game: dict[int, list[str]] = {}
    for entry in (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.game_id.in_(game_ids),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        .all()
    ):
        by_game.setdefault(entry.game_id, []).append(entry.source)
    for ug in games:
        ug.subscription_sources = by_game.get(ug.game_id) or None


@router.get("", response_model=list[UserGameRead])
def get_library(
    user: User = Depends(current_user),
    include_hidden: bool = False,
    limit: int = Query(500, le=500),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    # Ordered so that offset/limit pages never repeat or skip a row.
    query = _base_library_query(user, db, include_hidden).order_by(UserGame.id)
    games = query.offset(offset).limit(limit).all()
    _attach_subscription_sources(db, user, games)
    activity.attach_activity_flags(db, user.id, games)
    return games


@router.get("/hidden", response_model=list[UserGameRead])
def get_hidden_games(user: User = Depends(current_user), db: Session = Depends(get_db)):
    games = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.user_id == user.id, UserGame.hidden.is_(True))
        .order_by(UserGame.playtime_minutes.desc())
        .all()
    )
    activity.attach_activity_flags(db, user.id, games)
    return games


@router.get("/game/{game_id}", response_model=UserGameRead)
def get_user_game(game_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .join(Game)
        .filter(UserGame.user_id == user.id, Game.id == game_id)
        .first()
    )
    if not ug:
        raise HTTPException(status_code=404, detail="Game not in library")
    activity.attach_activity_flags(db, user.id, [ug])
    return ug


@router.patch("/game/{game_id}", response_model=UserGameRead)
def update_user_game(
    game_id: int,
    update: UserGameUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .join(Game)
        .filter(UserGame.user_id == user.id, Game.id == game_id)
        .first()
    )
    if not ug:
        raise HTTPException(status_code=404, detail="Game not in library")

    if update.status_locked is False:
        # "Reset to auto" — the server recomputes from this row's own
        # playtime/achievements rather than trusting whatever `status` the
        # client sent, which could be a stale client-side guess.
        ug.status = compute_auto_status(
            ug.playtime_minutes or 0,
            ug.achievement_count or 0,
            ug.achievement_unlocked or 0,
            float(ug.achievement_score or 0.0),
            has_last_played_signal=ug.last_played is not None,
        )
        ug.status_locked = False
        ug.status_updated_at = datetime.now(timezone.utc)
    elif update.status is not None:
        if update.status not in VALID_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {VALID_STATUSES}")
        ug.status = update.status
        ug.status_locked = True  # user explicitly set — protect from auto-overwrite
        ug.status_updated_at = datetime.now(timezone.utc)

    # Distinguishes "field omitted" (leave alone) from "field explicitly
    # null" (clear the rating) — an `is not None` check alone can't express
    # clearing a rating, since it would look identical to the field never
    # having been sent.
    if "personal_rating" in update.model_fields_set:
        if update.personal_rating is not None and not 1 <= update.personal_rating <= 10:
            raise HTTPException(status_code=422, detail="Rating must be 1-10")
        ug.personal_rating = update.personal_rating

    if update.notes is not None:
        ug.notes = update.notes

    if update.hidden is not None:
        ug.hidden = update.hidden

    if update.is_favorite is not None:
        ug.is_favorite = update.is_favorite

    # Trophy Hunt is orthogonal to lifecycle status: never alter status,
    # status_locked, or auto-pause when updating it.
    if update.trophy_hunting is False:
        ug.trophy_hunting = False
        ug.trophy_hunt_goal = None
    elif update.trophy_hunting is True:
        ug.trophy_hunting = True
        if "trophy_hunt_goal" in update.model_fields_set and update.trophy_hunt_goal is not None:
            ug.trophy_hunt_goal = update.trophy_hunt_goal
        elif ug.trophy_hunt_goal not in VALID_TROPHY_HUNT_GOALS:
            ug.trophy_hunt_goal = "full"
    elif "trophy_hunt_goal" in update.model_fields_set:
        if ug.trophy_hunting:
            ug.trophy_hunt_goal = update.trophy_hunt_goal or "full"
        else:
            ug.trophy_hunt_goal = None

    db.commit()
    db.refresh(ug)

    # A status/favorite/rating/hidden change can shift Stats, Continue Playing
    # (a game just marked "played" must not come back from the cache) and
    # Discover's candidate filtering, so every library-derived cache goes.
    from services.library_cache import library_changed

    library_changed(user.id)

    activity.attach_activity_flags(db, user.id, [ug])
    return ug


@router.patch("/sources/{source_id}", response_model=UserGameRead)
def update_source_format(
    source_id: int,
    format: str = Body(..., embed=True),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    Correct whether one ownership record is digital or physical — the one
    fact no sync provider can report on its own (see UserGameSource.format's
    own docstring). Available for any owned game on any platform, not just
    manually-added ones: Steam/Xbox default to digital because that's always
    true, but PlayStation's "majority digital, some physical" split can only
    be corrected by a human who actually knows which is which.

    Targets a specific source by id, not by (game_id, platform): format is
    part of what makes a source unique, so "the ps5 source" can mean two
    different rows if a game is owned on ps5 both ways at once.
    """
    if format not in ("digital", "physical"):
        raise HTTPException(status_code=400, detail="format must be 'digital' or 'physical'")

    source = (
        db.query(UserGameSource)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGameSource.id == source_id, UserGame.user_id == user.id)
        .first()
    )
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    user_game_id = source.user_game_id
    platform_label = platforms.label(source.platform)
    source.format = format
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"This game already has a {format} entry for {platform_label}.",
        )

    from services.library_cache import library_changed
    library_changed(user.id)

    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.id == user_game_id)
        .first()
    )
    activity.attach_activity_flags(db, user.id, [ug])
    return ug


@router.patch("/sources/{source_id}/platform", response_model=UserGameRead)
def correct_source_platform(
    source_id: int,
    platform: str = Body(..., embed=True),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    Correct a source stuck on the generic PLAYSTATION bucket to a specific
    console. Reported live: a real PSN sync can still land there — Ghost of
    Tsushima's trophy data had nothing console-specific for PSNAWP's
    title_platform to report at sync time (see psn_sync.upsert_title's own
    fallback) — and unlike add_source, which only ever creates a brand new
    row, there was no way to fix an *existing* one without deleting it and
    losing everything already synced onto it (playtime, trophies, points).
    This updates platform in place, so all of that stays intact.

    Refuses to "correct" a source onto the generic PLAYSTATION value
    itself — that would just recreate the exact confusion this endpoint
    exists to resolve.
    """
    if platform == platforms.PLAYSTATION:
        raise HTTPException(
            status_code=400,
            detail="Pick a specific console (PS4, PS5, ...), not the generic PlayStation value.",
        )
    if not platforms.is_valid_source(platform):
        raise HTTPException(status_code=400, detail=f"Unrecognized platform: {platform!r}")

    source = (
        db.query(UserGameSource)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGameSource.id == source_id, UserGame.user_id == user.id)
        .first()
    )
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    user_game_id = source.user_game_id
    format_label = source.format
    platform_label = platforms.label(platform)
    source.platform = platform
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"This game already has a {format_label} entry for {platform_label}.",
        )

    from services.library_cache import library_changed
    library_changed(user.id)

    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.id == user_game_id)
        .first()
    )
    activity.attach_activity_flags(db, user.id, [ug])
    return ug


@router.post("/game/{game_id}/sources", response_model=UserGameRead)
def add_source(
    game_id: int,
    platform: str = Body(...),
    format: str = Body("digital"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    Record an additional copy of a game — same game, a different platform
    and/or format (e.g. a title owned three separate ways at once: Steam
    digital, PS4 physical, PS4 digital) — each is its own ownership
    record, and none of the existing update
    paths can create a new one: update_user_game only edits UserGame-level
    fields, and update_source_format above only flips an *existing*
    source's format, it can't add one.

    Also creates the library entry itself (the UserGame row) if this game
    isn't owned yet, rather than 404ing — this is the same endpoint the
    catalog page's "+ Add another copy" calls whether the game is already
    in the library or not, and a catalog-only game (found via search, or
    just added via a pasted Steam link — see catalog.add_catalog_game)
    genuinely has no UserGame row until its first source is recorded. The
    Game itself must still exist, though: game_id doesn't get invented
    here, only game_id -> UserGame.

    Idempotent by design, via library_rollup.upsert_source: calling this
    again with a platform/format combination the game is already recorded
    under updates that row in place rather than erroring or duplicating it.
    """
    if format not in ("digital", "physical"):
        raise HTTPException(status_code=400, detail="format must be 'digital' or 'physical'")
    if not platforms.is_valid_source(platform):
        raise HTTPException(status_code=400, detail=f"Unrecognized platform: {platform!r}")

    if not db.query(Game.id).filter(Game.id == game_id).first():
        raise HTTPException(status_code=404, detail="Game not found")

    ug = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game_id)
        .first()
    )
    if ug is None:
        ug = UserGame(user_id=user.id, game_id=game_id)
        db.add(ug)
        db.flush()

    library_rollup.upsert_source(db, ug, platform, format=format)
    library_rollup.recompute(db, ug)
    db.commit()

    # A new source can add a game to the library for the first time, and
    # recompute() above can shift playtime/status/achievement aggregates —
    # both feed the cached stats header (see update_user_game's own
    # invalidation for the same reasoning).
    from services.library_cache import library_changed
    library_changed(user.id)

    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.id == ug.id)
        .first()
    )
    activity.attach_activity_flags(db, user.id, [ug])
    return ug


@router.delete("/sources/{source_id}", response_model=UserGameRead)
def remove_source(
    source_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    Drop one ownership record — the counterpart to add_source above, for
    when a copy no longer applies (e.g. a physical disc that got sold).

    Refuses to remove a game's only remaining source: a UserGame with zero
    sources has no ownership evidence behind it at all, which nothing else
    in this codebase expects (recompute() itself is a no-op on an empty
    source list). If the game truly isn't owned anymore, hiding it is the
    existing path for that, not deleting every source out from under it.
    """
    source = (
        db.query(UserGameSource)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGameSource.id == source_id, UserGame.user_id == user.id)
        .first()
    )
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    user_game_id = source.user_game_id
    remaining = (
        db.query(UserGameSource)
        .filter(UserGameSource.user_game_id == user_game_id)
        .count()
    )
    if remaining <= 1:
        raise HTTPException(
            status_code=400,
            detail="Can't remove the only copy of a game — hide the game instead if you no longer own it.",
        )

    db.delete(source)
    db.flush()

    ug = db.query(UserGame).filter(UserGame.id == user_game_id).first()
    library_rollup.recompute(db, ug)
    db.commit()

    # recompute() above can shift playtime/status/achievement aggregates —
    # see add_source's own invalidation for the same reasoning.
    from services.library_cache import library_changed
    library_changed(user.id)

    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.id == user_game_id)
        .first()
    )
    activity.attach_activity_flags(db, user.id, [ug])
    return ug


@router.patch("/sources/{source_id}/current", response_model=UserGameRead)
def set_source_current(
    source_id: int,
    current: bool = Body(..., embed=True),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    Mark (or unmark) one source as "the one I'm playing" — a user-set fact,
    not something inferred. The auto-detected version of this (whichever
    source has the most recent last_played) breaks down for a manually
    recorded copy: it never has a last_played at all, since nothing synced
    it, so a physical-only game had no way to be marked as played.

    At most one source per game should be current. Rather than a DB
    constraint, that's enforced here by always clearing every sibling
    before setting this one — see 0043's own docstring for why.
    """
    source = (
        db.query(UserGameSource)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGameSource.id == source_id, UserGame.user_id == user.id)
        .first()
    )
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    user_game_id = source.user_game_id
    if current:
        (
            db.query(UserGameSource)
            .filter(UserGameSource.user_game_id == user_game_id, UserGameSource.id != source_id)
            .update({"is_current": False})
        )
    source.is_current = current
    db.commit()

    from services.library_cache import library_changed
    library_changed(user.id)

    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.id == user_game_id)
        .first()
    )
    activity.attach_activity_flags(db, user.id, [ug])
    return ug


def _ordered_platform_refs(db: Session, game_id: int) -> list[GamePlatformRef]:
    return (
        db.query(GamePlatformRef)
        .filter(GamePlatformRef.game_id == game_id)
        .order_by(GamePlatformRef.platform, GamePlatformRef.platform_game_id, GamePlatformRef.id)
        .all()
    )


@router.get("/game/{game_id}/platform-refs", response_model=list[GamePlatformRefRead])
def get_game_platform_refs(
    game_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Return platform IDs linked to a game in the current user's library."""
    owned = (
        db.query(UserGame.id)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game_id)
        .first()
    )
    if owned is None:
        raise HTTPException(status_code=404, detail="Game not in library")
    return _ordered_platform_refs(db, game_id)


@router.delete("/game/{game_id}/platform-refs/{ref_id}", response_model=UnlinkPlatformRefResponse)
def unlink_game_platform_ref(
    game_id: int,
    ref_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Unlink one duplicate platform ID so the next platform sync recreates it separately.

    Refuses to remove the last remaining ref for a platform on the game.
    """
    owned = (
        db.query(UserGame.id)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game_id)
        .first()
    )
    if owned is None:
        raise HTTPException(status_code=404, detail="Game not in library")

    ref = (
        db.query(GamePlatformRef)
        .filter(GamePlatformRef.id == ref_id, GamePlatformRef.game_id == game_id)
        .first()
    )
    if ref is None:
        raise HTTPException(status_code=404, detail="Platform ID not found for this game")

    platform_count = (
        db.query(GamePlatformRef)
        .filter(GamePlatformRef.game_id == game_id, GamePlatformRef.platform == ref.platform)
        .count()
    )
    if platform_count <= 1:
        raise HTTPException(
            status_code=409,
            detail="Cannot remove the last platform ID for this platform.",
        )

    removed_id = ref.id
    removed_platform = ref.platform
    removed_platform_game_id = ref.platform_game_id
    db.delete(ref)
    db.commit()

    from services.library_cache import library_changed
    library_changed(user.id)

    remaining = _ordered_platform_refs(db, game_id)
    return UnlinkPlatformRefResponse(
        removed_ref_id=removed_id,
        platform=removed_platform,
        platform_game_id=removed_platform_game_id,
        message=(
            f"Unlinked {removed_platform_game_id}. "
            "Run a platform sync to recreate it as its own library entry."
        ),
        remaining_refs=[GamePlatformRefRead.model_validate(r) for r in remaining],
    )


@router.post("/merge", response_model=LibraryMergeResponse)
def merge_library_games(
    payload: LibraryMergeRequest,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Manually fold a duplicate library entry (`loser_game_id`) into `winner_game_id`.

    Refuses with HTTP 409 when both entries carry distinct platform IDs on the
    same platform unless `allow_same_platform_conflict` is explicitly True.
    """
    from services import game_merge
    from services.library_cache import library_changed

    if payload.loser_game_id == payload.winner_game_id:
        raise HTTPException(status_code=400, detail="Cannot merge a game into itself")

    loser_ug = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == payload.loser_game_id)
        .first()
    )
    winner_ug = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == payload.winner_game_id)
        .first()
    )
    if loser_ug is None or winner_ug is None:
        raise HTTPException(status_code=404, detail="One or both games were not found in your library")

    loser = db.query(Game).filter(Game.id == payload.loser_game_id).first()
    winner = db.query(Game).filter(Game.id == payload.winner_game_id).first()
    if loser is None or winner is None:
        raise HTTPException(status_code=404, detail="One or both games were not found")

    conflict_reason = game_merge.conflicts(db, loser=loser, winner=winner)
    if conflict_reason is not None and not payload.allow_same_platform_conflict:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "same_platform_conflict",
                "message": (
                    f"These entries appear to be separate purchases ({conflict_reason}). "
                    "Confirm if you want to merge them anyway."
                ),
            },
        )

    retention_days = user.merge_history_retention_days if user.merge_history_retention_days is not None else 90
    survivor, history = game_merge.merge_and_record(
        db,
        user_id=user.id,
        loser=loser,
        winner=winner,
        merge_source="manual",
        retention_days=retention_days,
    )
    db.commit()
    library_changed(user.id)

    ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.user_id == user.id, UserGame.game_id == survivor.id)
        .first()
    )
    activity.attach_activity_flags(db, user.id, [ug])
    base = UserGameRead.model_validate(ug).model_dump()
    return LibraryMergeResponse(**base, merge_id=history.id)


@router.get("/merges", response_model=list[MergeHistoryRead])
def list_recent_merges(
    include_undone: bool = Query(False),
    winner_game_id: Optional[int] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Return recent merge history rows for the current user, newest first."""
    from services import game_merge

    query = db.query(MergeHistory).filter(MergeHistory.user_id == user.id)
    if winner_game_id is not None:
        query = query.filter(MergeHistory.winner_game_id == winner_game_id)
    if not include_undone:
        query = query.filter(MergeHistory.undone_at.is_(None))
    rows = query.order_by(MergeHistory.created_at.desc(), MergeHistory.id.desc()).limit(limit).all()

    results: list[MergeHistoryRead] = []
    for row in rows:
        can_undo = (
            row.undone_at is None
            and db.get(Game, row.winner_game_id) is not None
            and not game_merge.has_newer_merge(db, user.id, row)
        )
        results.append(
            MergeHistoryRead(
                id=row.id,
                winner_game_id=row.winner_game_id,
                loser_game_id=row.loser_game_id,
                winner_name=row.winner_name,
                loser_name=row.loser_name,
                merge_source=row.merge_source,
                created_at=row.created_at,
                undone_at=row.undone_at,
                can_undo=can_undo,
            )
        )
    return results


@router.post("/merges/{merge_id}/undo", response_model=UndoMergeResponse)
def undo_library_merge(
    merge_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Undo a recorded manual merge and restore both library entries."""
    from services import game_merge
    from services.library_cache import library_changed

    try:
        result = game_merge.undo_merge(db, user_id=user.id, merge_id=merge_id)
    except game_merge.MergeUndoError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )

    if result.restored_user_game is None or result.winner_user_game is None:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "undo_incomplete",
                "message": "Could not restore both library entries for this merge.",
            },
        )

    db.commit()
    library_changed(user.id)

    restored_ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.id == result.restored_user_game.id)
        .first()
    )
    winner_ug = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.id == result.winner_user_game.id)
        .first()
    )
    if restored_ug is None or winner_ug is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "undo_incomplete",
                "message": "Could not reload both library entries after undoing the merge.",
            },
        )
    activity.attach_activity_flags(db, user.id, [restored_ug, winner_ug])

    return UndoMergeResponse(
        merge_id=result.merge_id,
        restored=UserGameRead.model_validate(restored_ug),
        winner=UserGameRead.model_validate(winner_ug),
        undone_at=result.undone_at,
    )


@router.post("/recalculate-statuses")
def recalculate_statuses(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    Re-apply the auto-status logic to all non-locked user_games using existing
    playtime/achievement data — no Steam API calls required.
    """

    games = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.status_locked.is_(False))
        .all()
    )

    before = {ug.id: ug.status for ug in games}
    for ug in games:
        ug.status = compute_auto_status(
            ug.playtime_minutes or 0,
            ug.achievement_count or 0,
            ug.achievement_unlocked or 0,
            float(ug.achievement_score or 0.0),
            has_last_played_signal=ug.last_played is not None,
        )

    db.flush()
    activity.apply_auto_pause(db, user.id)
    updated = sum(1 for ug in games if before.get(ug.id) != ug.status)

    db.commit()

    from services.library_cache import library_changed
    library_changed(user.id)

    return {"updated": updated, "total": len(games)}


@router.get("/sync-status")
def get_sync_status(steam_id: str = Depends(current_steam_id), db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not user:
        return {"status": "not_started"}

    account = sync_state.steam_account(db, steam_id)
    if account is None:
        return {"status": "not_started"}

    now = datetime.now(timezone.utc)
    if sync_state.is_stale(account, now):
        account.sync_started_at = None
        db.commit()

    game_count = db.query(UserGame).filter(UserGame.user_id == user.id).count()
    last_sync = account.last_sync_at.isoformat() if account.last_sync_at else None
    extra = {
        "sources": [s.model_dump() for s in sync_status.build_sources(db, user)],
        "details": sync_status.build_details(db, user, now).model_dump(),
    }

    if account.sync_started_at is not None:
        return {"status": "syncing", "game_count": game_count, "last_sync_at": last_sync, **extra}
    if account.sync_last_error:
        return {
            "status": "error",
            "error": account.sync_last_error,
            "game_count": game_count,
            "last_sync_at": last_sync,
            **extra,
        }
    if not account.last_sync_at:
        return {"status": "syncing", **extra}
    return {"status": "complete", "last_sync_at": last_sync, "game_count": game_count, **extra}


@router.post("/sync", status_code=202)
async def trigger_sync(
    background_tasks: BackgroundTasks,
    steam_id: str = Depends(current_steam_id),
    db: Session = Depends(get_db),
    force: bool = Query(False, description="Bypass 5-minute cooldown (manual Sync)"),
):
    now = datetime.now(timezone.utc)
    user = sync_state.user_for_identity(db, platforms.STEAM, steam_id)
    account = sync_state.ensure_account(db, user, platforms.STEAM, steam_id)

    if account.sync_started_at is not None:
        if sync_state.is_stale(account, now):
            account.sync_started_at = None
        else:
            return {"status": "syncing", "steam_id": steam_id}

    if account.last_sync_at and not force:
        since = _ensure_aware_utc(now) - _ensure_aware_utc(account.last_sync_at)
        if since < timedelta(minutes=5):
            return {"status": "recently_synced", "steam_id": steam_id}

    account.sync_started_at = now
    sync_state.clear_result(account)
    db.commit()

    background_tasks.add_task(_sync_library_bg, steam_id)
    return {"status": "syncing", "steam_id": steam_id}


def _steam_library_is_unseen(db: Session, user: User, steam_id: str) -> bool:
    """True when this Steam account never synced or the user has no games yet."""
    account = sync_state.steam_account(db, steam_id)
    if account is None or account.last_sync_at is None:
        return True
    return db.query(UserGame.id).filter(UserGame.user_id == user.id).first() is None


async def _sync_library_bg(steam_id: str) -> None:
    from sqlalchemy.orm import joinedload
    from database import SessionLocal
    from api.steam import (
        fetch_owned_games, fetch_player_summary, fetch_achievements,
        upsert_user, upsert_game, upsert_user_game, SteamCallStats, log_sync_summary, stop_message,
    )
    from config import get_settings
    from services import call_guard, call_policy

    started = time.monotonic()
    db = SessionLocal()
    user_id = None
    call_stats = SteamCallStats()
    try:
        profile = await fetch_player_summary(steam_id, stats=call_stats)
        if not profile:
            logger.warning("Sync skipped: Steam profile not found for %s", steam_id)
            sync_state.set_steam_error(steam_id, sync_messages.STEAM_PROFILE_NOT_FOUND)
            return

        user = upsert_user(db, steam_id, profile)
        user_id = user.id
        games_raw = await fetch_owned_games(steam_id, stats=call_stats)

        # GetOwnedGames answers an empty list both for a private profile and
        # for a public profile whose "Game details" are private. With nothing
        # imported yet that must not end as an empty "success"; an empty answer
        # for a library that already has games is left alone (never wipe or alarm).
        if not games_raw and _steam_library_is_unseen(db, user, steam_id):
            logger.warning("Sync found no games and nothing imported yet for %s", steam_id)
            sync_state.set_steam_error(steam_id, sync_messages.STEAM_PROFILE_PRIVATE)
            return

        played = [g for g in games_raw if g.get("playtime_forever", 0) > 0]
        played_ids = {g["appid"] for g in played}

        # Owned games Steam reports as 0 playtime but we already have achievement rows:
        # still refresh achievements (avoids wiping zeros in the unplayed pass).
        for ug in (
            db.query(UserGame)
            .options(joinedload(UserGame.game))
            .filter(UserGame.user_id == user.id)
            .all()
        ):
            g = ug.game
            if g is None or g.steam_appid is None:
                continue
            aid = g.steam_appid
            if aid in played_ids:
                continue
            if (ug.achievement_unlocked or 0) > 0 or (ug.achievement_count or 0) > 0:
                sg = next((x for x in games_raw if x["appid"] == aid), None)
                if sg:
                    played.append(sg)
                    played_ids.add(aid)

        unplayed = [
            g
            for g in games_raw
            if g.get("playtime_forever", 0) == 0 and g["appid"] not in played_ids
        ]

        # Fetch achievements for every owned game. Steam often reports playtime_forever=0
        # for titles you still have achievements on (offline play, alt clients, sync lag).
        # Previously only "played" rows hit GetPlayerAchievements — unplayed never did.
        games_for_achievements = played + unplayed
        logger.info(
            "Library sync: fetching achievements for %d owned games (%d with playtime>0, %d with 0)",
            len(games_for_achievements),
            len(played),
            len(unplayed),
        )

        ach_call_count = 0
        ach_fetched = 0
        ach_skipped = 0
        # One client for every achievement call in this sync — a fresh
        # AsyncClient per game paid a TCP/TLS handshake ~300 times; a shared
        # client keeps the connection alive across the whole run. Pacing is
        # the steam_web bucket's job, inside fetch_achievements.
        claim = sync_state.ensure_account(db, user, platforms.STEAM, steam_id)
        async with httpx.AsyncClient(timeout=15) as steam_client:
            for sg in games_for_achievements:
                game = upsert_game(db, sg)
                ach = await fetch_achievements(steam_id, sg["appid"], client=steam_client, stats=call_stats)
                ach_call_count += 1
                if ach is not None:
                    ach_fetched += 1
                else:
                    ach_skipped += 1
                await upsert_user_game(db, user, game, sg, ach, steam_id=steam_id)

                # Commit every 10 games instead of once per game (upsert_game/
                # upsert_user_game only flush now) — bounds how long any one
                # transaction stays open during a sync that's mostly waiting on
                # Steam's API, without going back to a per-game round trip. The
                # same commit refreshes the claim so a sync killed by a restart
                # is recognised as abandoned soon after.
                if ach_call_count % 10 == 0:
                    sync_state.heartbeat(claim, datetime.now(timezone.utc))
                    db.commit()

        account = sync_state.ensure_account(db, user, platforms.STEAM, steam_id)
        account.last_sync_at = datetime.now(timezone.utc)
        sync_state.record_stop(account, call_stats.stopped, stop_message(call_stats.stopped))
        if call_stats.stopped is None:
            call_guard.finish_sync(get_settings().redis_url, "steam_web", ok=True)
        db.commit()
        log_sync_summary(
            steam_id, len(games_raw), ach_fetched, ach_skipped, call_stats, time.monotonic() - started
        )

        try:
            await _enrich_batch(db)
        except Exception:
            logger.exception("Post-sync enrichment failed (non-fatal)")
    except (call_policy.CallBlocked, call_guard.CallFailed) as exc:
        # The shared rules held Steam back (a cap, a rest or outages): say so, not "check the key".
        reason = exc.reason if isinstance(exc, call_policy.CallBlocked) else "failed"
        logger.warning("Sync stopped (%s) for %s", reason, steam_id)
        sync_state.set_steam_error(steam_id, stop_message(reason), sync_state.outcome_for_stop(reason))
    except Exception:
        logger.exception("Sync failed for %s", steam_id)
        sync_state.set_steam_error(
            steam_id,
            "Library sync failed. Check STEAM_API_KEY, Docker can reach the internet, and backend logs.",
        )
    finally:
        # Games are committed every ten, so even a failed run leaves a changed
        # library behind: Stats must show fresh numbers and Discover's
        # owned-edition exclusion must see newly-synced games.
        if user_id is not None:
            from services.library_cache import library_changed
            library_changed(user_id)
        try:
            db.close()
        except Exception:
            pass
        sync_state.clear_steam_started(steam_id)


async def _enrich_batch(db) -> None:
    """
    Enrich up to 50 unenriched games with IGDB + HLTB data after a sync.

    Previously the single biggest unthrottled burst in the app — up to ~150
    IGDB calls back to back. Rate limiting now lives in the shared limiter
    (services.rate_limiter) at the igdb_query/fetch_hltb_times chokepoints;
    this loop only needs to stop once that budget runs out for this run.
    """
    try:
        from models import Game
        from api.igdb import enrich_game
        from api.hltb import enrich_game_hltb
        from services.rate_limiter import RateLimitTimeout

        igdb_pending = db.query(Game).filter(Game.igdb_enriched_at.is_(None)).limit(50).all()
        igdb_done = 0
        for game in igdb_pending:
            try:
                await enrich_game(game, db)
                igdb_done += 1
            except RateLimitTimeout:
                logger.info("Post-sync IGDB enrichment stopping early — rate limit budget exhausted "
                            "(%d/%d processed)", igdb_done, len(igdb_pending))
                break
            except Exception:
                pass

        hltb_pending = db.query(Game).filter(Game.hltb_enriched_at.is_(None)).limit(30).all()
        hltb_done = 0
        for game in hltb_pending:
            try:
                await enrich_game_hltb(game, db)
                hltb_done += 1
            except RateLimitTimeout:
                logger.info("Post-sync HLTB enrichment stopping early — rate limit budget exhausted "
                            "(%d/%d processed)", hltb_done, len(hltb_pending))
                break
            except Exception:
                pass

        if igdb_pending or hltb_pending:
            logger.info("Post-sync enrichment: %d IGDB, %d HLTB", len(igdb_pending), len(hltb_pending))
    except Exception:
        logger.exception("Post-sync enrichment failed (non-fatal)")
