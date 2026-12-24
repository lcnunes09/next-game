"""
Turning a fetched Nintendo Switch library into library entries.

Kept separate from services/nintendo.py, which only knows how to *read* the
Moon API. This is the part that knows about our schema — same split as
xbox_sync.py/psn_sync.py, and the same single-id-namespace shape xbox_sync.py
has: a Switch title has exactly one identifier (application_id), unlike PSN's
two separate id namespaces.

No achievement/points fields are ever passed to upsert_source — the Switch
has no achievement/trophy system at all, ever. compute_auto_status() needs no
Nintendo-specific branch: it already handles a game with real playtime and no
achievement evidence, which is exactly what every Nintendo title looks like,
the same shape an achievement-less Steam title already has today.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

import platforms
from models import Game, GamePlatformRef, User, UserGame
from services import library_rollup, switch_play_days
from services.nintendo import NintendoTitle

logger = logging.getLogger(__name__)


def _find_game(db: Session, title: NintendoTitle) -> Game | None:
    ref = (
        db.query(GamePlatformRef)
        .filter(
            GamePlatformRef.platform == platforms.SWITCH,
            GamePlatformRef.platform_game_id == title.application_id,
        )
        .first()
    )
    return ref.game if ref else None


def upsert_game(db: Session, title: NintendoTitle) -> Game:
    """
    Find or create the Game behind a Switch title, keyed by its
    application_id.

    Matching to an existing Steam/Xbox/PlayStation game by name is
    deliberately not attempted here, the same call every other platform
    sync already makes: a wrong name match silently gives a game the wrong
    metadata. IGDB matching with a confidence score already runs over
    every unenriched game regardless of platform — nothing Switch-specific
    needed there.
    """
    game = _find_game(db, title)
    if game is None:
        game = Game(name=title.name or "Unknown Switch title")
        db.add(game)
        db.flush()
        db.add(GamePlatformRef(
            game_id=game.id,
            platform=platforms.SWITCH,
            platform_game_id=title.application_id,
        ))

    # Once a game has a confirmed IGDB match, that match's own name is
    # authoritative — the same rule every other platform sync already
    # follows (see psn_sync.py's upsert_game for the confirmed real-account
    # case this protects against).
    if not game.igdb_id:
        game.name = title.name or game.name
    if title.image_url and not game.header_image:
        game.header_image = title.image_url

    db.flush()
    return game


def upsert_title(db: Session, user: User, title: NintendoTitle) -> UserGame:
    """Record one Switch title as evidence behind a library entry."""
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

    library_rollup.upsert_source(
        db,
        user_game,
        platforms.SWITCH,
        platform_game_id=title.application_id,
        playtime_minutes=title.playtime_minutes,
        last_played=title.last_played,
    )
    library_rollup.recompute(db, user_game)
    switch_play_days.record_days(db, user, game.id, title.play_dates)
    return user_game


def import_library(db: Session, user: User, titles: list[NintendoTitle]) -> dict:
    """
    Import a whole fetched library.

    One failing title must not abandon the rest — an unfamiliar shape in a
    single response should cost that game, not the sync.
    """
    imported = failed = 0
    with_playtime = 0

    for title in titles:
        # Each title gets its own savepoint. Catching the exception is not
        # enough on its own: a failed flush leaves the session unusable, so
        # the *next* title and the final commit would fail too — one bad
        # row would abandon the whole import, which is the opposite of the
        # intent.
        try:
            with db.begin_nested():
                upsert_title(db, user, title)
            imported += 1
            with_playtime += title.playtime_minutes is not None and title.playtime_minutes > 0
        except Exception:  # noqa: BLE001
            failed += 1
            logger.warning("Switch: skipped %r — %s", title.name, "import failed", exc_info=True)

    db.commit()
    logger.info(
        "Switch import: %d title(s), %d with playtime, %d failed",
        imported, with_playtime, failed,
    )
    return {
        "imported": imported,
        "with_playtime": with_playtime,
        "failed": failed,
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }
