"""
Turning a fetched PlayStation library into library entries.

Kept separate from services/psn.py, which only knows how to *read* PSN. This is
the part that knows about our schema — same split as xbox_sync.py, and the
same reasoning: one user_game_sources row per title, the existing rollup
derives the library entry, and compute_auto_status() needs no PSN-specific
branch. A title with trophy progress but no reported playtime looks exactly
like an Xbox title with no MinutesPlayed, which the status logic already
handles.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

import platforms
from models import Game, GamePlatformRef, PlatformAccount, User, UserGame, UserGameSource
from services import completion_capture, library_rollup
from services.psn import PSNTitle

logger = logging.getLogger(__name__)


def _find_game(db: Session, title: PSNTitle) -> Game | None:
    # title_id (title_stats) and np_communication_id (trophy_titles) are two
    # separate Sony id namespaces (see services/psn.py's module docstring) —
    # a trophy-only title (no title_id at all, since it never matched a
    # played-titles entry by name) has only the latter. Without this
    # fallback, every sync re-ran _find_game with title_id="" and always
    # missed, so upsert_game always created a brand new Game for the same
    # real trophy-only title on every single sync: a title whose
    # trophy-list name shares no words with its playtime-list name (so
    # the name-join in psn.py never connects them) would keep spawning a
    # fresh duplicate row each time, not just the same duplicate twice.
    for identifier in (title.title_id, title.np_communication_id):
        if not identifier:
            continue
        ref = (
            db.query(GamePlatformRef)
            .filter(
                GamePlatformRef.platform == platforms.PLAYSTATION,
                GamePlatformRef.platform_game_id == identifier,
            )
            .first()
        )
        if ref:
            return ref.game
    return None


def upsert_game(db: Session, title: PSNTitle) -> Game:
    """
    Find or create the Game behind a PSN title, keyed by its PSN title id
    (or, absent one, its np_communication_id — see _find_game).

    Matching to an existing Steam/Xbox game by name is deliberately not
    attempted here, the same call the Xbox sync made: a wrong name match
    silently gives a game the wrong metadata. IGDB matching with a confidence
    score already exists and runs over every unenriched game regardless of
    platform — nothing PSN-specific needed there.
    """
    game = _find_game(db, title)
    if game is None:
        game = Game(name=title.name)
        db.add(game)
        db.flush()
        identifier = title.title_id or title.np_communication_id
        if identifier:
            db.add(GamePlatformRef(
                game_id=game.id,
                platform=platforms.PLAYSTATION,
                platform_game_id=identifier,
            ))

    # Once a game has a confirmed IGDB match, that match's own name is
    # authoritative — confirmed on a real account: title_stats reports "DEATH
    # STRANDING™" (the base game's name) even for a Director's Cut purchase,
    # so every sync silently reverted the display name back to the base game
    # after IGDB had already matched the edition-specific catalog entry.
    if not game.igdb_id:
        game.name = title.name or game.name
    # A gap-fill, never a replacement: IGDB's cover (via enrichment) is
    # preferred when a confident match exists, but titles that never match —
    # or haven't been enriched yet — would otherwise show no image at all.
    if title.image_url and not game.header_image:
        game.header_image = title.image_url
    db.flush()
    return game


def upsert_title(db: Session, user: User, title: PSNTitle) -> UserGame:
    """Record one PSN title as evidence behind a library entry."""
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

    # Which specific console(s) this title's trophy data reports — real
    # per-title evidence from PSNAWP (see PSNTitle.consoles' own docstring),
    # not a guess. A cross-gen title with one shared trophy list can
    # legitimately report both PS4 and PS5 activity, so this writes one
    # UserGameSource per console rather than collapsing to one row. Falls
    # back to the generic PLAYSTATION bucket when trophy data had nothing
    # console-specific — better than silently dropping the ownership record.
    extra: dict = {}
    if title.np_communication_id:
        extra["np_communication_id"] = title.np_communication_id
    if title.earned_tiers is not None:
        extra["earned_tiers"] = dict(title.earned_tiers)
    if title.defined_tiers is not None:
        extra["defined_tiers"] = dict(title.defined_tiers)

    consoles = title.consoles or frozenset({platforms.PLAYSTATION})
    sources = []
    for console in consoles:
        source = library_rollup.upsert_source(
            db,
            user_game,
            console,
            platform_game_id=title.title_id or title.np_communication_id or None,
            # None, never 0: a title with trophy progress but no title_stats
            # match reports no playtime at all, and zero would assert the game
            # was never touched.
            playtime_minutes=title.playtime_minutes,
            last_played=title.last_played,
            achievements_unlocked=title.trophies_unlocked,
            achievements_total=title.trophies_total,
            completion_pct=title.completion_pct,
            points_earned=title.points_earned,
            points_total=title.points_total,
            # platform_game_id above only holds np_communication_id when
            # title_id is absent — a per-trophy detail fetch (see
            # services/achievement_detail.py) always needs the real
            # np_communication_id specifically, so it's kept here too,
            # independent of which id happened to win the field above.
            platform_extra=extra or None,
        )
        sources.append(source)

    if consoles != {platforms.PLAYSTATION}:
        # A sync from before per-console tracking existed may have left a
        # generic PLAYSTATION row for this exact title, now superseded by
        # the specific console(s) above. Left in place, recompute() would
        # sum both and double-count playtime/achievements.
        for stale in (
            db.query(UserGameSource)
            .filter(
                UserGameSource.user_game_id == user_game.id,
                UserGameSource.platform == platforms.PLAYSTATION,
            )
            .all()
        ):
            db.delete(stale)
        db.flush()

    library_rollup.recompute(db, user_game)
    for source in sources:
        completion_capture.capture_completion_date_sync(db, user_game, source)
    return user_game


def import_library(db: Session, user: User, titles: list[PSNTitle], *, trophy_level: int | None = None) -> dict:
    """
    Import a whole fetched library.

    One failing title must not abandon the rest — same savepoint-per-title
    approach as the Xbox import, for the same reason: catching the exception
    alone is not enough, since a failed flush leaves the session unusable for
    every title after it.
    """
    imported = failed = 0
    with_playtime = with_trophies = 0

    for title in titles:
        try:
            with db.begin_nested():
                upsert_title(db, user, title)
            imported += 1
            with_playtime += title.playtime_minutes is not None
            with_trophies += title.trophies_total is not None
        except Exception:  # noqa: BLE001
            failed += 1
            logger.warning("PSN: skipped %r — import failed", title.name, exc_info=True)

    if trophy_level is not None:
        account = (
            db.query(PlatformAccount)
            .filter(
                PlatformAccount.user_id == user.id,
                PlatformAccount.platform == platforms.PLAYSTATION,
            )
            .first()
        )
        if account is not None:
            account.trophy_level = trophy_level

    db.commit()
    logger.info(
        "PSN import: %d title(s), %d with playtime, %d with trophies, %d failed",
        imported, with_playtime, with_trophies, failed,
    )
    return {
        "imported": imported,
        "with_playtime": with_playtime,
        "with_trophies": with_trophies,
        "failed": failed,
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }
