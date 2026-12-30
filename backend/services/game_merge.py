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
from typing import Optional

from sqlalchemy.orm import Session

from models import (
    Game,
    GamePlatformRef,
    PlaytimeSnapshot,
    SwitchPlayDay,
    Recommendation,
    SubscriptionCatalogEntry,
    UserGame,
    UserGameSource,
    UserWishlist,
)
from services import library_rollup, play_changes

logger = logging.getLogger(__name__)

#: Columns the database only lets one row hold at a time (partial unique
#: indexes). They have to be released by the loser before the winner takes them.
_UNIQUE_FIELDS = ("steam_appid", "igdb_id")

#: Tables that reference a game and have no per-user uniqueness to reconcile —
#: their rows can simply be repointed.
_SIMPLE_TABLES = ("recommendation_delivered", "recommendation_feedback", "user_review", "play_changes")


def conflicts(db: Session, loser: Game, winner: Game) -> Optional[str]:
    """
    Why these two rows must not be folded together, or None if they may be.

    A merge always costs one library entry, which is right when the two rows
    are one game and wrong when they are two. The signal that they are two is
    the platform itself: if Steam lists both under different app ids, you own
    two things, however alike IGDB thinks the names are.

    This is not hypothetical. Enriching a library merged "Ori and the Blind
    Forest" into "Ori and the Blind Forest: Definitive Edition" — the edition
    suffix is stripped as noise, so the names matched exactly — and merged
    "Life is Strange 2" into a row that wrongly carried its IGDB id. Both were
    games the user owned, and both silently disappeared.
    """
    for platform in _shared_platforms(db, loser, winner):
        loser_ids = _platform_ids(db, loser, platform)
        winner_ids = _platform_ids(db, winner, platform)
        if loser_ids and winner_ids and loser_ids != winner_ids:
            return (
                f"owned separately on {platform}: "
                f"{sorted(loser_ids)} and {sorted(winner_ids)}"
            )
    return None


def _shared_platforms(db: Session, loser: Game, winner: Game) -> set:
    """Platforms on which *both* rows are in someone's library."""
    return _owned_platforms(db, loser) & _owned_platforms(db, winner)


def _owned_platforms(db: Session, game: Game) -> set:
    rows = (
        db.query(UserGameSource.platform)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGame.game_id == game.id)
        .all()
    )
    return {platform for (platform,) in rows}


def _platform_ids(db: Session, game: Game, platform: str) -> set:
    """
    Every id this platform uses for this game, from both places one can live.

    UserGameSource is the one that matters: the Steam sync records the app id
    there and never touches game_platform_refs, so a guard that read only the
    refs table saw nothing for a freshly synced game and let the merge through.
    """
    sources = (
        db.query(UserGameSource.platform_game_id)
        .join(UserGame, UserGame.id == UserGameSource.user_game_id)
        .filter(UserGame.game_id == game.id, UserGameSource.platform == platform)
        .all()
    )
    refs = (
        db.query(GamePlatformRef.platform_game_id)
        .filter_by(game_id=game.id, platform=platform)
        .all()
    )
    return {value for (value,) in list(sources) + list(refs) if value}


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
    _merge_subscription_catalog(db, loser, winner)
    _merge_playtime_snapshots(db, loser, winner)
    _merge_switch_play_days(db, loser, winner)
    # Merged totals are not play: both games start from a fresh baseline.
    play_changes.forget_game(db, loser.id)
    play_changes.forget_game(db, winner.id)
    _repoint_simple_tables(db, loser, winner)
    _fill_gaps(db, loser, winner)

    db.delete(loser)
    db.flush()
    logger.info("Merged game %s into %s (%r)", loser.id, winner.id, winner.name)
    return winner


def _merge_platform_refs(db: Session, loser: Game, winner: Game) -> None:
    """
    Move every platform id across.

    All of them: the refs table is unique on (platform, platform_game_id), not
    on (game_id, platform), so one game may legitimately hold two Steam app ids
    — a base game and its definitive edition, say. Dropping the loser's ref
    "because the winner already has one for that platform" deleted a real
    ownership record, and the next sync then saw the app id as missing and
    rebuilt the duplicate row the merge had just removed.
    """
    for ref in db.query(GamePlatformRef).filter_by(game_id=loser.id).all():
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
                # Both rows have a source for the same platform — not
                # necessarily a real duplicate. Confirmed on a real account:
                # PSN can list one game's playtime and its trophies as two
                # separate entries that only converge here, after an IGDB
                # match. Deleting the clash outright would silently drop
                # whichever half arrived second on every future sync.
                _fill_source_gaps(clash, source)
                db.delete(source)

        # The losing entry still holds those sources in its ORM collection, and
        # UserGame cascades delete-orphan — so without reloading it here, the
        # delete below would take the sources we just repointed with it.
        db.flush()
        db.refresh(losing_entry)

        if losing_entry.status_locked and not surviving.status_locked:
            surviving.status = losing_entry.status
            surviving.status_locked = True
            surviving.status_updated_at = losing_entry.status_updated_at
        elif losing_entry.status_locked and surviving.status_locked and losing_entry.status != surviving.status:
            # Both sides were set by hand, to different statuses — a
            # duplicate-platform-entry case (e.g. paused on one platform's
            # row while another platform's row for the same title is
            # separately locked). Neither can just be assumed stale; take
            # whichever was actually set more recently. A missing timestamp
            # never outranks a real one, and if neither has one, the
            # survivor keeps what it already had rather than picking blind.
            if losing_entry.status_updated_at and (
                surviving.status_updated_at is None
                or losing_entry.status_updated_at > surviving.status_updated_at
            ):
                logger.info(
                    "Merge status conflict for user %s, game %s: loser's %r (%s) "
                    "is more recent than survivor's %r (%s) — taking loser's",
                    losing_entry.user_id, winner.id,
                    losing_entry.status, losing_entry.status_updated_at,
                    surviving.status, surviving.status_updated_at,
                )
                surviving.status = losing_entry.status
                surviving.status_updated_at = losing_entry.status_updated_at
            else:
                logger.info(
                    "Merge status conflict for user %s, game %s: keeping survivor's "
                    "%r (%s) over loser's %r (%s)",
                    losing_entry.user_id, winner.id,
                    surviving.status, surviving.status_updated_at,
                    losing_entry.status, losing_entry.status_updated_at,
                )
        surviving.is_favorite = surviving.is_favorite or losing_entry.is_favorite
        surviving.personal_rating = surviving.personal_rating or losing_entry.personal_rating
        surviving.notes = surviving.notes or losing_entry.notes
        surviving.hidden = surviving.hidden and losing_entry.hidden

        db.delete(losing_entry)
        db.flush()

        # Combining sources can change what the aggregates should say — a
        # playtime-only entry gaining trophies for the first time, say.
        # recompute() already leaves a user-set status alone.
        library_rollup.recompute(db, surviving)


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


def _merge_subscription_catalog(db: Session, loser: Game, winner: Game) -> None:
    """
    Repoint Game Pass / PS Plus catalog membership.

    game_id is ON DELETE CASCADE on this table — without repointing first,
    `db.delete(loser)` below silently drops the loser's catalog membership
    instead of moving it, and a title that was correctly showing up under
    Game Pass disappears from it the moment it gets IGDB-matched and merged
    into an existing row: a title stuck unmatched (so never reaching this
    merge path at all) would start vanishing from Game Pass the day a
    matching fix lets it match and merge for the first time.

    Uniqueness is per (game_id, source) for global rows (user_id is null —
    Game Pass) and per (game_id, source, user_id) for account-scoped ones
    (PS Plus) — filtering on all three either way finds the real clash.
    """
    for entry in db.query(SubscriptionCatalogEntry).filter_by(game_id=loser.id).all():
        clash = (
            db.query(SubscriptionCatalogEntry)
            .filter_by(game_id=winner.id, source=entry.source, user_id=entry.user_id)
            .first()
        )
        db.delete(entry) if clash else setattr(entry, "game_id", winner.id)
    db.flush()


def _merge_playtime_snapshots(db: Session, loser: Game, winner: Game) -> None:
    """
    Move the loser's weekly playtime rows onto the winner so the history is not
    lost with it (game_id cascades on delete — specs/playtime-snapshots.md).
    Where the winner already has a row for the same user, platform and week,
    the winner's row stays: both hold the same lifetime total for that week.
    """
    for row in db.query(PlaytimeSnapshot).filter_by(game_id=loser.id).all():
        clash = (
            db.query(PlaytimeSnapshot)
            .filter_by(user_id=row.user_id, game_id=winner.id, platform=row.platform, week_start=row.week_start)
            .first()
        )
        if clash:
            db.delete(row)
        else:
            row.game_id = winner.id
    db.flush()


def _merge_switch_play_days(db: Session, loser: Game, winner: Game) -> None:
    """Move the loser's Switch play days onto the winner; a day the winner
    already has stays as it is (specs/playtime-snapshots.md, Phase 3)."""
    for row in db.query(SwitchPlayDay).filter_by(game_id=loser.id).all():
        clash = (
            db.query(SwitchPlayDay)
            .filter_by(user_id=row.user_id, game_id=winner.id, play_date=row.play_date)
            .first()
        )
        if clash:
            db.delete(row)
        else:
            row.game_id = winner.id
    db.flush()


def _repoint_simple_tables(db: Session, loser: Game, winner: Game) -> None:
    from sqlalchemy import text

    for table in _SIMPLE_TABLES:
        db.execute(
            text(f"UPDATE {table} SET game_id = :winner WHERE game_id = :loser"),
            {"winner": winner.id, "loser": loser.id},
        )
    db.flush()


#: Fields two same-platform sources can disagree on when they represent one
#: real game split across two catalog listings — playtime from one, trophies
#: from the other, confirmed on a real account (PSN's own "Trophy Set" and
#: bundle-SKU listings).
_SOURCE_GAP_FIELDS = (
    "platform_game_id", "playtime_minutes", "last_played",
    "achievements_unlocked", "achievements_total", "completion_pct",
    "points_earned", "points_total",
)


_ACHIEVEMENT_FIELDS = (
    "achievements_unlocked", "achievements_total", "completion_pct",
    "points_earned", "points_total",
)


def _extra_has_fuller_achievements(target: UserGameSource, extra: UserGameSource) -> bool:
    """True when `extra` carries a strictly fuller achievement list than `target`."""
    if extra.achievements_total is None or target.achievements_total is None:
        return False
    if extra.achievements_total > target.achievements_total:
        return True
    if extra.achievements_total == target.achievements_total:
        return (extra.achievements_unlocked or 0) > (target.achievements_unlocked or 0)
    return False


def _fill_source_gaps(target: UserGameSource, extra: UserGameSource) -> None:
    """Take anything `target` is missing from `extra`, and prefer the fuller
    achievement list when both same-platform sources report totals. `extra` is
    deleted by the caller right after this."""
    if _extra_has_fuller_achievements(target, extra):
        for field in _ACHIEVEMENT_FIELDS:
            value = getattr(extra, field, None)
            if value is not None:
                setattr(target, field, value)
    for field in _SOURCE_GAP_FIELDS:
        if getattr(target, field, None) is None and getattr(extra, field, None) is not None:
            setattr(target, field, getattr(extra, field))


def _fill_gaps(db: Session, loser: Game, winner: Game) -> None:
    """Take anything the winner is missing — never overwrite what it has."""
    for field in _UNIQUE_FIELDS:
        _hand_over_unique(db, loser, winner, field)

    for field in (
        "header_image", "capsule_image", "description",
        "developer", "publisher", "release_year", "hltb_main", "hltb_extra",
        "hltb_completionist", "hltb_enriched_at", "steam_tags",
        "steam_appid_checked_at",
    ):
        if not getattr(winner, field, None) and getattr(loser, field, None):
            setattr(winner, field, getattr(loser, field))


def _hand_over_unique(db: Session, loser: Game, winner: Game, field: str) -> None:
    """
    Move a value the database only lets one row hold.

    The loser has to let go first. Assigning to the winner and deleting the
    loser in one flush leaves both rows holding the value while the UPDATE
    runs — SQLAlchemy emits UPDATEs before DELETEs — and the partial unique
    index rejects it. That is what killed the hourly enrichment batch:
    "Into the Breach" existed as both a Steam library row and a catalog row,
    and the merge raised UniqueViolation on ix_games_steam_appid.
    """
    value = getattr(loser, field, None)
    if value is None:
        return

    setattr(loser, field, None)
    db.flush()

    if not getattr(winner, field, None):
        setattr(winner, field, value)
        db.flush()
