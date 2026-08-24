"""
Folding two rows that turn out to be the same game.

This happens when a title imported from one platform is later matched to an
IGDB record that another row already holds — an Xbox game you own that is also
sitting in the discover catalog, say. Left alone you get two rows for one game:
the catalog would keep offering it to you as something new, because "already in
your library" is decided by a join on game_id.

Merging is deliberately conservative. Everything that points at the losing row
is repointed at the winner, and anything the user created by hand takes
precedence over anything a sync produced.
"""
import logging

from sqlalchemy.orm import Session

from models import (
    Game,
    GamePlatformRef,
    Recommendation,
    UserGame,
    UserGameSource,
    UserWishlist,
)

logger = logging.getLogger(__name__)

#: Tables that reference a game and have no per-user uniqueness to reconcile —
#: their rows can simply be repointed.
_SIMPLE_TABLES = ("recommendation_delivered", "recommendation_feedback",
                  "user_game_feedback", "user_review")


def merge(db: Session, loser: Game, winner: Game) -> Game:
    """
    Fold `loser` into `winner` and delete it. Returns the surviving row.

    The winner should be the row with the better metadata — normally the one
    that already had the IGDB match.
    """
    if loser.id == winner.id:
        return winner

    _merge_platform_refs(db, loser, winner)
    _merge_library_entries(db, loser, winner)
    _merge_recommendations(db, loser, winner)
    _merge_wishlist(db, loser, winner)
    _repoint_simple_tables(db, loser, winner)
    _fill_gaps(loser, winner)

    db.delete(loser)
    db.flush()
    logger.info("Merged game %s into %s (%r)", loser.id, winner.id, winner.name)
    return winner


def _merge_platform_refs(db: Session, loser: Game, winner: Game) -> None:
    """Move each platform id across, unless the winner already has one."""
    existing = {
        r.platform for r in db.query(GamePlatformRef).filter_by(game_id=winner.id).all()
    }
    for ref in db.query(GamePlatformRef).filter_by(game_id=loser.id).all():
        if ref.platform in existing:
            db.delete(ref)
        else:
            ref.game_id = winner.id
    db.flush()


def _merge_library_entries(db: Session, loser: Game, winner: Game) -> None:
    """
    Combine the two library entries, keeping the user's own choices.

    A status the user set by hand, a rating, a note or a favourite must survive:
    those are the things a sync is never allowed to overwrite, and a merge is no
    different.
    """
    for losing_entry in db.query(UserGame).filter_by(game_id=loser.id).all():
        surviving = (
            db.query(UserGame)
            .filter_by(user_id=losing_entry.user_id, game_id=winner.id)
            .first()
        )
        if surviving is None:
            losing_entry.game_id = winner.id
            db.flush()
            continue

        for source in db.query(UserGameSource).filter_by(user_game_id=losing_entry.id).all():
            clash = (
                db.query(UserGameSource)
                .filter_by(user_game_id=surviving.id, platform=source.platform)
                .first()
            )
            if clash is None:
                source.user_game_id = surviving.id
            else:
                db.delete(source)

        # The losing entry still holds those sources in its ORM collection, and
        # UserGame cascades delete-orphan — so without reloading it here, the
        # delete below would take the sources we just repointed with it.
        db.flush()
        db.refresh(losing_entry)

        if losing_entry.status_locked and not surviving.status_locked:
            surviving.status = losing_entry.status
            surviving.status_locked = True
        surviving.is_favorite = surviving.is_favorite or losing_entry.is_favorite
        surviving.personal_rating = surviving.personal_rating or losing_entry.personal_rating
        surviving.notes = surviving.notes or losing_entry.notes
        surviving.hidden = surviving.hidden and losing_entry.hidden

        db.delete(losing_entry)
        db.flush()


def _merge_recommendations(db: Session, loser: Game, winner: Game) -> None:
    for rec in db.query(Recommendation).filter_by(game_id=loser.id).all():
        clash = (
            db.query(Recommendation)
            .filter_by(user_id=rec.user_id, game_id=winner.id)
            .first()
        )
        db.delete(rec) if clash else setattr(rec, "game_id", winner.id)
    db.flush()


def _merge_wishlist(db: Session, loser: Game, winner: Game) -> None:
    for item in db.query(UserWishlist).filter_by(game_id=loser.id).all():
        clash = (
            db.query(UserWishlist)
            .filter_by(user_id=item.user_id, game_id=winner.id)
            .first()
        )
        db.delete(item) if clash else setattr(item, "game_id", winner.id)
    db.flush()


def _repoint_simple_tables(db: Session, loser: Game, winner: Game) -> None:
    from sqlalchemy import text

    for table in _SIMPLE_TABLES:
        db.execute(
            text(f"UPDATE {table} SET game_id = :winner WHERE game_id = :loser"),
            {"winner": winner.id, "loser": loser.id},
        )
    db.flush()


def _fill_gaps(loser: Game, winner: Game) -> None:
    """Take anything the winner is missing — never overwrite what it has."""
    for field in (
        "steam_appid", "header_image", "capsule_image", "description",
        "developer", "publisher", "release_year", "hltb_main", "hltb_extra",
        "hltb_completionist", "hltb_enriched_at", "steam_tags",
    ):
        if not getattr(winner, field, None) and getattr(loser, field, None):
            setattr(winner, field, getattr(loser, field))
