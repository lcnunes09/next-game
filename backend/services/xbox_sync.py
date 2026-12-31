"""
Turning a fetched Xbox library into library entries.

Kept separate from services/xbox.py, which only knows how to *read* Xbox. This
is the part that knows about our schema: it writes one user_game_sources row per
title and lets the existing rollup derive the library entry, exactly as the
Steam sync does. compute_auto_status() needs no Xbox-specific branch — it
already handles a game with zero playtime but a last-played signal, which is
what an Xbox title with no MinutesPlayed looks like.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

import platforms
from models import Game, GamePlatformRef, User, UserGame, UserGameSource
from services import achievement_detail, completion_capture, library_rollup
from services.xbox import XboxTitle

logger = logging.getLogger(__name__)


def _find_game(db: Session, title: XboxTitle) -> Game | None:
    ref = (
        db.query(GamePlatformRef)
        .filter(
            GamePlatformRef.platform == platforms.XBOX,
            GamePlatformRef.platform_game_id == title.title_id,
        )
        .first()
    )
    return ref.game if ref else None


def upsert_game(db: Session, title: XboxTitle) -> Game:
    """
    Find or create the Game behind an Xbox title, keyed by its Xbox id.

    Matching to an existing Steam game by name is deliberately not attempted
    here. On a real account no Xbox-native title overlapped the Steam library —
    the overlaps were all Windows-detected titles, which never reach this far —
    and a wrong name match silently gives a game the wrong metadata. IGDB
    matching with a confidence score is the next phase's job.
    """
    game = _find_game(db, title)
    if game is None:
        game = Game(name=title.name)
        db.add(game)
        db.flush()
        db.add(GamePlatformRef(
            game_id=game.id,
            platform=platforms.XBOX,
            platform_game_id=title.title_id,
        ))

    # Once a game has a confirmed IGDB match, that match's own name is
    # authoritative — a platform's own catalog listing shouldn't silently
    # override an edition-specific IGDB match on every sync (see
    # psn_sync.py's upsert_game for the confirmed real-account case).
    if not game.igdb_id:
        game.name = title.name or game.name
    if title.display_image and not game.header_image:
        game.header_image = title.display_image
    # Xbox's own genres are coarse ("Action & adventure") but real, and they keep
    # a title out of the catalog cleanup, which deletes games with none.
    if title.genres and not game.genres:
        game.genres = title.genres
    if title.release_year and not game.release_year:
        game.release_year = title.release_year

    db.flush()
    return game


def is_xbox_mythic_auto(
    *,
    completion_pct: float | None = None,
    achievements_unlocked: int | None = None,
    achievements_total: int | None = None,
    gamerscore: int | None = None,
    gamerscore_total: int | None = None,
) -> bool:
    """Auto Mythic rule: 100% completion or >= 1000G earned on a > 1000G title."""
    if completion_pct is not None and float(completion_pct) == 100.0:
        return True
    if (
        achievements_total
        and achievements_unlocked is not None
        and achievements_unlocked == achievements_total
    ):
        return True
    if (
        gamerscore is not None
        and gamerscore >= 1000
        and gamerscore_total is not None
        and gamerscore_total > 1000
    ):
        return True
    return False


def is_xbox_mythic_source(
    extra: dict | None,
    *,
    completion_pct: float | None = None,
    achievements_unlocked: int | None = None,
    achievements_total: int | None = None,
    gamerscore: int | None = None,
    gamerscore_total: int | None = None,
) -> bool:
    """Resolve effective Mythic status honoring explicit manual overrides."""
    meta = extra if isinstance(extra, dict) else {}
    manual = meta.get("mythic_manual")
    if isinstance(manual, bool):
        return manual
    if meta.get("mythic_unlocked") is True:
        return True
    return is_xbox_mythic_auto(
        completion_pct=completion_pct,
        achievements_unlocked=achievements_unlocked,
        achievements_total=achievements_total,
        gamerscore=gamerscore,
        gamerscore_total=gamerscore_total,
    )


def _compute_mythic_extra(title: XboxTitle, existing_extra: dict | None) -> dict | None:
    """Derive permanent Mythic unlock metadata from base-game completion or heuristic.

    An explicit bool ``mythic_manual`` always wins across re-syncs. Otherwise,
    once auto-unlocked, Mythic stays true even if later DLC adds achievements
    and drops overall completion below 100%.
    """
    extra = dict(existing_extra) if isinstance(existing_extra, dict) else {}
    manual = extra.get("mythic_manual")
    if isinstance(manual, bool):
        extra["mythic_unlocked"] = manual
        return extra

    if extra.get("mythic_unlocked") is True:
        return extra

    entries = title.achievement_entries or []
    base_entries = [e for e in entries if e.get("is_base_game") is True]
    candidates = base_entries if base_entries else entries

    unlocked_now = False
    unlocked_at_iso = None
    if candidates and all(bool(e.get("unlocked")) for e in candidates):
        unlocked_now = True
        timestamps = [
            e["unlocked_at"]
            for e in candidates
            if isinstance(e.get("unlocked_at"), datetime)
        ]
        if timestamps:
            unlocked_at_iso = max(timestamps).isoformat()
    elif is_xbox_mythic_auto(
        completion_pct=title.completion_pct,
        achievements_unlocked=title.achievements_unlocked if not candidates else None,
        achievements_total=title.achievements_total if not candidates else None,
        gamerscore=title.gamerscore,
        gamerscore_total=title.gamerscore_total,
    ):
        unlocked_now = True

    if unlocked_now:
        extra["mythic_unlocked"] = True
        if "mythic_unlocked_at" not in extra:
            extra["mythic_unlocked_at"] = unlocked_at_iso
        return extra

    return extra or None


def upsert_title(db: Session, user: User, title: XboxTitle) -> UserGame:
    """Record one Xbox title as evidence behind a library entry."""
    game = upsert_game(db, title)

    user_game = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game.id)
        .first()
    )
    if user_game is None:
        user_game = UserGame(user_id=user.id, game_id=game.id)
        db.add(user_game)
        db.flush()

    existing_source = (
        db.query(UserGameSource)
        .filter(
            UserGameSource.user_game_id == user_game.id,
            UserGameSource.platform == platforms.XBOX,
        )
        .first()
    )
    platform_extra = _compute_mythic_extra(
        title, existing_source.platform_extra if existing_source is not None else None
    )

    source = library_rollup.upsert_source(
        db,
        user_game,
        platforms.XBOX,
        platform_game_id=title.title_id,
        # None, never 0: some Xbox titles report no playtime at all, and zero
        # would assert the game was never touched.
        playtime_minutes=title.playtime_minutes,
        last_played=title.last_played,
        achievements_unlocked=title.achievements_unlocked,
        achievements_total=title.achievements_total,
        completion_pct=title.completion_pct,
        points_earned=title.gamerscore,
        points_total=title.gamerscore_total,
        platform_extra=platform_extra,
    )
    # Xbox's achievements call already returns full per-achievement detail
    # for free alongside the counts (see services/xbox.py's _decorate) —
    # persisted here, during the normal sync, unlike Steam/PSN detail which
    # is fetched lazily on demand (services/achievement_detail.py).
    if title.achievement_entries:
        achievement_detail.upsert_achievements(db, source, title.achievement_entries)
    library_rollup.recompute(db, user_game)
    completion_capture.capture_completion_date_sync(db, user_game, source)
    return user_game


def import_library(db: Session, user: User, titles: list[XboxTitle]) -> dict:
    """
    Import a whole fetched library.

    One failing title must not abandon the rest — an unfamiliar shape in a
    single response should cost that game, not the sync.
    """
    imported = failed = 0
    with_playtime = with_achievements = 0

    for title in titles:
        # Each title gets its own savepoint. Catching the exception is not
        # enough on its own: a failed flush leaves the session unusable, so the
        # *next* title and the final commit would fail too — one bad row would
        # abandon the whole import, which is the opposite of the intent.
        try:
            with db.begin_nested():
                upsert_title(db, user, title)
            imported += 1
            with_playtime += title.playtime_minutes is not None
            with_achievements += title.achievements_total is not None
        except Exception:  # noqa: BLE001
            failed += 1
            logger.warning("Xbox: skipped %r — %s", title.name, "import failed", exc_info=True)

    db.commit()
    logger.info(
        "Xbox import: %d title(s), %d with playtime, %d with achievements, %d failed",
        imported, with_playtime, with_achievements, failed,
    )
    return {
        "imported": imported,
        "with_playtime": with_playtime,
        "with_achievements": with_achievements,
        "failed": failed,
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }
