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
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from models import (
    Game,
    GamePlatformRef,
    MergeHistory,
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

_GAP_FIELDS = (
    "header_image", "capsule_image", "description",
    "developer", "publisher", "release_year", "hltb_main", "hltb_extra",
    "hltb_completionist", "hltb_enriched_at", "steam_tags",
    "steam_appid_checked_at",
)

_EXCLUDED_GAME_COLUMNS = frozenset({
    "metadata_embedding",
    "metadata_embedding_version",
    "metadata_embedded_at",
})

_USER_GAME_OVERWRITE_FIELDS = (
    "status",
    "status_locked",
    "status_updated_at",
    "is_favorite",
    "personal_rating",
    "notes",
    "hidden",
)

_DATETIME_GAME_COLUMNS = frozenset({
    col.name for col in Game.__table__.columns if col.type.__class__.__name__ == "DateTime"
})
_DATETIME_USER_GAME_COLUMNS = frozenset({
    col.name for col in UserGame.__table__.columns if col.type.__class__.__name__ == "DateTime"
})
_DATETIME_SOURCE_COLUMNS = frozenset({
    col.name for col in UserGameSource.__table__.columns if col.type.__class__.__name__ == "DateTime"
})


class MergeUndoError(Exception):
    """Domain error raised when a merge cannot be safely undone."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass
class UndoMergeResult:
    merge_id: int
    restored_user_game: Optional[UserGame]
    winner_user_game: Optional[UserGame]
    undone_at: datetime


def _serialize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc).isoformat()
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return None
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    return value


def _deserialize_value(value: Any, is_datetime: bool = False) -> Any:
    if value is None or not is_datetime:
        return value
    if isinstance(value, datetime):
        return value
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def _snapshot_model(obj: Any, excluded: frozenset[str] = frozenset()) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for col in obj.__table__.columns:
        if col.name in excluded:
            continue
        data[col.name] = _serialize_value(getattr(obj, col.name))
    return data


def _values_equal(current: Any, recorded_after: Any, is_datetime: bool = False) -> bool:
    if is_datetime:
        if current is None and recorded_after is None:
            return True
        if current is None or recorded_after is None:
            return False
        cur_dt = current if current.tzinfo is not None else current.replace(tzinfo=timezone.utc)
        rec_dt = _deserialize_value(recorded_after, is_datetime=True)
        return cur_dt == rec_dt
    return _serialize_value(current) == recorded_after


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


def merge(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> Game:
    """
    Fold `loser` into `winner` and delete it. Returns the surviving row.

    The winner should be the row with the better metadata — normally the one
    that already had the IGDB match.
    """
    if loser.id == winner.id:
        return winner

    _merge_platform_refs(db, loser, winner, _snapshot=_snapshot)
    _merge_library_entries(db, loser, winner, _snapshot=_snapshot)
    _merge_recommendations(db, loser, winner, _snapshot=_snapshot)
    _merge_wishlist(db, loser, winner, _snapshot=_snapshot)
    _merge_subscription_catalog(db, loser, winner, _snapshot=_snapshot)
    _merge_playtime_snapshots(db, loser, winner, _snapshot=_snapshot)
    _merge_switch_play_days(db, loser, winner, _snapshot=_snapshot)
    # Merged totals are not play: both games start from a fresh baseline.
    play_changes.forget_game(db, loser.id)
    play_changes.forget_game(db, winner.id)
    _repoint_simple_tables(db, loser, winner, _snapshot=_snapshot)
    _fill_gaps(db, loser, winner, _snapshot=_snapshot)

    db.delete(loser)
    db.flush()
    logger.info("Merged game %s into %s (%r)", loser.id, winner.id, winner.name)
    return winner


def prune_expired_merge_history(db: Session, user_id: int, retention_days: int) -> int:
    """Delete merge_history rows older than `retention_days` for `user_id`.

    A value of 0 (or negative) disables pruning.
    """
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    deleted = (
        db.query(MergeHistory)
        .filter(MergeHistory.user_id == user_id, MergeHistory.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    return deleted


def merge_and_record_for_users(
    db: Session,
    user_retention_days: dict[int, int],
    loser: Game,
    winner: Game,
    merge_source: str = "auto",
) -> tuple[Game, list[MergeHistory]]:
    """Prune expired history for each user, snapshot `loser` and deltas once,
    merge, and store a `MergeHistory` row per user inside the caller's
    database transaction."""
    if not user_retention_days or loser.id == winner.id:
        return merge(db, loser=loser, winner=winner), []

    for user_id, retention_days in user_retention_days.items():
        prune_expired_merge_history(db, user_id, retention_days)

    loser_id = loser.id
    winner_id = winner.id
    loser_name = loser.name
    winner_name = winner.name

    snapshot: dict[str, Any] = {
        "loser_game": _snapshot_model(loser, excluded=_EXCLUDED_GAME_COLUMNS),
        "winner_unique_handed_over": {},
        "winner_gap_fills": {},
        "moved_platform_refs": [],
        "loser_user_games": [],
        "repointed_children": {
            "recommendations": [],
            "wishlist": [],
            "subscription_catalog_entries": [],
            "playtime_snapshots": [],
            "switch_play_days": [],
            "simple_tables": {},
        },
    }

    survivor = merge(db, loser=loser, winner=winner, _snapshot=snapshot)

    now = datetime.now(timezone.utc)
    histories: list[MergeHistory] = []
    for user_id in user_retention_days:
        history = MergeHistory(
            user_id=user_id,
            winner_game_id=winner_id,
            loser_game_id=loser_id,
            winner_name=winner_name,
            loser_name=loser_name,
            merge_source=merge_source,
            snapshot_json=snapshot,
            created_at=now,
        )
        db.add(history)
        histories.append(history)
    db.flush()
    return survivor, histories


def merge_and_record(
    db: Session,
    user_id: int,
    loser: Game,
    winner: Game,
    merge_source: str = "manual",
    retention_days: int = 90,
) -> tuple[Game, MergeHistory]:
    """Prune expired history, snapshot `loser` and deltas, merge, and store
    a `MergeHistory` row inside the caller's database transaction."""
    survivor, histories = merge_and_record_for_users(
        db,
        {user_id: retention_days},
        loser=loser,
        winner=winner,
        merge_source=merge_source,
    )
    return survivor, histories[0]


def _merge_platform_refs(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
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
        if _snapshot is not None:
            _snapshot["moved_platform_refs"].append({
                "id": ref.id,
                "platform": ref.platform,
                "platform_game_id": ref.platform_game_id,
            })
        ref.game_id = winner.id
    db.flush()


def _merge_library_entries(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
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
            if _snapshot is not None:
                _snapshot["loser_user_games"].append({
                    "data": _snapshot_model(losing_entry),
                    "repointed": True,
                    "surviving_user_game_id": None,
                    "surviving_changes": {},
                    "sources": [],
                })
            losing_entry.game_id = winner.id
            db.flush()
            continue

        ug_entry_snap: Optional[dict[str, Any]] = None
        surviving_before: dict[str, Any] = {}
        if _snapshot is not None:
            ug_entry_snap = {
                "data": _snapshot_model(losing_entry),
                "repointed": False,
                "surviving_user_game_id": surviving.id,
                "surviving_changes": {},
                "sources": [],
            }
            surviving_before = {
                field: _serialize_value(getattr(surviving, field))
                for field in _USER_GAME_OVERWRITE_FIELDS
            }

        for source in db.query(UserGameSource).filter_by(user_game_id=losing_entry.id).all():
            clash = (
                db.query(UserGameSource)
                .filter_by(user_game_id=surviving.id, platform=source.platform)
                .first()
            )
            if clash is None:
                if ug_entry_snap is not None:
                    ug_entry_snap["sources"].append({
                        "data": _snapshot_model(source),
                        "action": "repointed",
                        "clash_source_id": None,
                        "clash_gap_fills": {},
                    })
                source.user_game_id = surviving.id
            else:
                # Both rows have a source for the same platform — not
                # necessarily a real duplicate. Confirmed on a real account:
                # PSN can list one game's playtime and its trophies as two
                # separate entries that only converge here, after an IGDB
                # match. Deleting the clash outright would silently drop
                # whichever half arrived second on every future sync.
                clash_fills: dict[str, dict[str, Any]] = {}
                _fill_source_gaps(clash, source, _fills=clash_fills if ug_entry_snap is not None else None)
                if ug_entry_snap is not None:
                    ug_entry_snap["sources"].append({
                        "data": _snapshot_model(source),
                        "action": "merged_deleted",
                        "clash_source_id": clash.id,
                        "clash_gap_fills": clash_fills,
                    })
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

        if ug_entry_snap is not None:
            for field in _USER_GAME_OVERWRITE_FIELDS:
                after_val = _serialize_value(getattr(surviving, field))
                if after_val != surviving_before[field]:
                    ug_entry_snap["surviving_changes"][field] = {
                        "before": surviving_before[field],
                        "after": after_val,
                    }
            _snapshot["loser_user_games"].append(ug_entry_snap)

        db.delete(losing_entry)
        db.flush()

        # Combining sources can change what the aggregates should say — a
        # playtime-only entry gaining trophies for the first time, say.
        # recompute() already leaves a user-set status alone.
        library_rollup.recompute(db, surviving)


def _merge_recommendations(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
    for rec in db.query(Recommendation).filter_by(game_id=loser.id).all():
        clash = (
            db.query(Recommendation)
            .filter_by(user_id=rec.user_id, game_id=winner.id)
            .first()
        )
        if clash:
            db.delete(rec)
        else:
            if _snapshot is not None:
                _snapshot["repointed_children"]["recommendations"].append(rec.id)
            rec.game_id = winner.id
    db.flush()


def _merge_wishlist(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
    for item in db.query(UserWishlist).filter_by(game_id=loser.id).all():
        clash = (
            db.query(UserWishlist)
            .filter_by(user_id=item.user_id, game_id=winner.id)
            .first()
        )
        if clash:
            db.delete(item)
        else:
            if _snapshot is not None:
                _snapshot["repointed_children"]["wishlist"].append(item.id)
            item.game_id = winner.id
    db.flush()


def _merge_subscription_catalog(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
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
        if clash:
            db.delete(entry)
        else:
            if _snapshot is not None:
                _snapshot["repointed_children"]["subscription_catalog_entries"].append(entry.id)
            entry.game_id = winner.id
    db.flush()


def _merge_playtime_snapshots(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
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
            if _snapshot is not None:
                _snapshot["repointed_children"]["playtime_snapshots"].append(row.id)
            row.game_id = winner.id
    db.flush()


def _merge_switch_play_days(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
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
            if _snapshot is not None:
                _snapshot["repointed_children"]["switch_play_days"].append(row.id)
            row.game_id = winner.id
    db.flush()


def _repoint_simple_tables(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
    for table in _SIMPLE_TABLES:
        if _snapshot is not None:
            ids = [
                row_id
                for (row_id,) in db.execute(
                    text(f"SELECT id FROM {table} WHERE game_id = :loser"),
                    {"loser": loser.id},
                ).all()
            ]
            if ids:
                _snapshot["repointed_children"]["simple_tables"][table] = ids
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


def _fill_source_gaps(
    target: UserGameSource,
    extra: UserGameSource,
    _fills: Optional[dict[str, dict[str, Any]]] = None,
) -> None:
    """Take anything `target` is missing from `extra`, and prefer the fuller
    achievement list when both same-platform sources report totals. `extra` is
    deleted by the caller right after this."""
    before: dict[str, Any] = {}
    if _fills is not None:
        before = {f: _serialize_value(getattr(target, f, None)) for f in _SOURCE_GAP_FIELDS}

    if _extra_has_fuller_achievements(target, extra):
        for field in _ACHIEVEMENT_FIELDS:
            value = getattr(extra, field, None)
            if value is not None:
                setattr(target, field, value)
    for field in _SOURCE_GAP_FIELDS:
        if getattr(target, field, None) is None and getattr(extra, field, None) is not None:
            setattr(target, field, getattr(extra, field))

    if _fills is not None:
        for field in _SOURCE_GAP_FIELDS:
            after_val = _serialize_value(getattr(target, field, None))
            if after_val != before[field]:
                _fills[field] = {"before": before[field], "after": after_val}


def _fill_gaps(
    db: Session,
    loser: Game,
    winner: Game,
    _snapshot: Optional[dict[str, Any]] = None,
) -> None:
    """Take anything the winner is missing — never overwrite what it has."""
    for field in _UNIQUE_FIELDS:
        handed = _hand_over_unique(db, loser, winner, field)
        if handed is not None and _snapshot is not None:
            _snapshot["winner_unique_handed_over"][field] = {"before": None, "after": handed}

    for field in _GAP_FIELDS:
        before_val = getattr(winner, field, None)
        loser_val = getattr(loser, field, None)
        if not before_val and loser_val:
            if _snapshot is not None:
                _snapshot["winner_gap_fills"][field] = {
                    "before": _serialize_value(before_val),
                    "after": _serialize_value(loser_val),
                }
            setattr(winner, field, loser_val)


def _hand_over_unique(db: Session, loser: Game, winner: Game, field: str) -> Any:
    """
    Move a value the database only lets one row hold.

    The loser has to let go first. Assigning to the winner and deleting the
    loser in one flush leaves both rows holding the value while the UPDATE
    runs — SQLAlchemy emits UPDATEs before DELETEs — and the partial unique
    index rejects it. That is what killed the hourly enrichment batch:
    "Into the Breach" existed as both a Steam library row and a catalog row,
    and the merge raised UniqueViolation on ix_games_steam_appid.

    Returns the handed-over value if `winner` took it, otherwise None.
    """
    value = getattr(loser, field, None)
    if value is None:
        return None

    setattr(loser, field, None)
    db.flush()

    if not getattr(winner, field, None):
        setattr(winner, field, value)
        db.flush()
        return value
    return None


def has_newer_merge(db: Session, user_id: int, record: MergeHistory) -> bool:
    return (
        db.query(MergeHistory.id)
        .filter(
            MergeHistory.user_id == user_id,
            MergeHistory.undone_at.is_(None),
            MergeHistory.id > record.id,
            or_(
                MergeHistory.winner_game_id == record.winner_game_id,
                MergeHistory.loser_game_id == record.winner_game_id,
            ),
        )
        .first()
        is not None
    )


def _preflight_unique_conflicts(
    db: Session,
    winner: Game,
    snapshot: dict[str, Any],
) -> None:
    loser_data = snapshot.get("loser_game") or {}
    handed_over = snapshot.get("winner_unique_handed_over") or {}

    for field in _UNIQUE_FIELDS:
        target_val = handed_over[field]["after"] if field in handed_over else loser_data.get(field)
        if target_val is None:
            continue
        holder = (
            db.query(Game)
            .filter(getattr(Game, field) == target_val, Game.id != winner.id)
            .first()
        )
        if holder is not None:
            raise MergeUndoError(
                409,
                "unique_conflict",
                f"Cannot undo: {field}={target_val} is now used by another game ({holder.name}).",
            )
        if field not in handed_over and getattr(winner, field) == target_val:
            raise MergeUndoError(
                409,
                "unique_conflict",
                f"Cannot undo: {field}={target_val} is now held by {winner.name}.",
            )

    for ref in snapshot.get("moved_platform_refs") or []:
        existing = (
            db.query(GamePlatformRef)
            .filter_by(platform=ref["platform"], platform_game_id=ref["platform_game_id"])
            .first()
        )
        if existing is not None and existing.game_id != winner.id:
            raise MergeUndoError(
                409,
                "unique_conflict",
                (
                    f"Cannot undo: platform ID {ref['platform']}:{ref['platform_game_id']} "
                    "is now linked to another game."
                ),
            )


def _build_restored_game(db: Session, original_id: int, loser_data: dict[str, Any]) -> Game:
    kwargs: dict[str, Any] = {}
    valid_cols = {c.name for c in Game.__table__.columns} - _EXCLUDED_GAME_COLUMNS - {"id"}
    for key, val in loser_data.items():
        if key not in valid_cols:
            continue
        kwargs[key] = _deserialize_value(val, is_datetime=key in _DATETIME_GAME_COLUMNS)

    if db.get(Game, original_id) is None:
        kwargs["id"] = original_id
    restored = Game(**kwargs)
    db.add(restored)
    db.flush()
    return restored


def _restore_source_kwargs(data: dict[str, Any], user_game_id: int) -> dict[str, Any]:
    valid_cols = {c.name for c in UserGameSource.__table__.columns} - {"id", "user_game_id"}
    kwargs: dict[str, Any] = {"user_game_id": user_game_id}
    for key, val in data.items():
        if key not in valid_cols:
            continue
        kwargs[key] = _deserialize_value(val, is_datetime=key in _DATETIME_SOURCE_COLUMNS)
    return kwargs


def _restore_user_game_kwargs(data: dict[str, Any], game_id: int) -> dict[str, Any]:
    valid_cols = {c.name for c in UserGame.__table__.columns} - {"id", "game_id"}
    kwargs: dict[str, Any] = {"game_id": game_id}
    for key, val in data.items():
        if key not in valid_cols:
            continue
        kwargs[key] = _deserialize_value(val, is_datetime=key in _DATETIME_USER_GAME_COLUMNS)
    return kwargs


def _restore_repointed_children(
    db: Session,
    winner_id: int,
    restored_id: int,
    children: dict[str, Any],
) -> None:
    model_map = (
        ("recommendations", Recommendation),
        ("wishlist", UserWishlist),
        ("subscription_catalog_entries", SubscriptionCatalogEntry),
        ("playtime_snapshots", PlaytimeSnapshot),
        ("switch_play_days", SwitchPlayDay),
    )
    for key, model_cls in model_map:
        ids = children.get(key) or []
        if ids:
            (
                db.query(model_cls)
                .filter(model_cls.id.in_(ids), model_cls.game_id == winner_id)
                .update({model_cls.game_id: restored_id}, synchronize_session=False)
            )
    simple_tables = children.get("simple_tables") or {}
    for table, ids in simple_tables.items():
        if table not in _SIMPLE_TABLES or not ids:
            continue
        for row_id in ids:
            db.execute(
                text(f"UPDATE {table} SET game_id = :restored WHERE id = :id AND game_id = :winner"),
                {"restored": restored_id, "id": row_id, "winner": winner_id},
            )
    db.flush()


def undo_merge(db: Session, user_id: int, merge_id: int) -> UndoMergeResult:
    """Undo a recorded merge inside the caller's transaction.

    Raises MergeUndoError with status 404 or 409 when undo cannot safely proceed.
    """
    record = (
        db.query(MergeHistory)
        .filter(MergeHistory.id == merge_id, MergeHistory.user_id == user_id)
        .first()
    )
    if record is None:
        raise MergeUndoError(404, "not_found", "Merge record not found.")
    if record.undone_at is not None:
        raise MergeUndoError(409, "already_undone", "This merge has already been undone.")

    winner = db.get(Game, record.winner_game_id)
    if winner is None:
        raise MergeUndoError(409, "winner_missing", "The merged game no longer exists.")

    if has_newer_merge(db, user_id, record):
        raise MergeUndoError(
            409,
            "newer_merge_exists",
            "Undo the newer merge involving this game first.",
        )

    snapshot = record.snapshot_json or {}
    _preflight_unique_conflicts(db, winner, snapshot)

    # 1. Release handed-over unique fields from winner only where still matching.
    for field, delta in (snapshot.get("winner_unique_handed_over") or {}).items():
        if getattr(winner, field, None) == delta["after"]:
            setattr(winner, field, delta["before"])
    db.flush()

    # 2. Recreate the losing Game row (reusing original id when free).
    restored_game = _build_restored_game(db, record.loser_game_id, snapshot.get("loser_game") or {})

    # 3. Move back recorded GamePlatformRef rows (or recreate if removed since merge).
    for ref_data in snapshot.get("moved_platform_refs") or []:
        existing = (
            db.query(GamePlatformRef)
            .filter_by(platform=ref_data["platform"], platform_game_id=ref_data["platform_game_id"])
            .first()
        )
        if existing is not None:
            existing.game_id = restored_game.id
        else:
            db.add(
                GamePlatformRef(
                    game_id=restored_game.id,
                    platform=ref_data["platform"],
                    platform_game_id=ref_data["platform_game_id"],
                )
            )
    db.flush()

    # 4. Restore losing UserGame / UserGameSource rows and roll back surviving deltas safely.
    restored_ug_for_user: Optional[UserGame] = None
    winner_ug_for_user: Optional[UserGame] = None

    for ug_snap in snapshot.get("loser_user_games") or []:
        ug_data = ug_snap.get("data") or {}
        if ug_snap.get("repointed"):
            repointed_ug = (
                db.query(UserGame)
                .filter_by(user_id=ug_data["user_id"], game_id=winner.id)
                .first()
            )
            if repointed_ug is not None:
                repointed_ug.game_id = restored_game.id
                db.flush()
                if repointed_ug.user_id == user_id:
                    restored_ug_for_user = repointed_ug
            continue

        restored_ug = UserGame(**_restore_user_game_kwargs(ug_data, restored_game.id))
        db.add(restored_ug)
        db.flush()

        surviving = (
            db.query(UserGame)
            .filter_by(user_id=ug_data["user_id"], game_id=winner.id)
            .first()
        )

        for src_snap in ug_snap.get("sources") or []:
            src_data = src_snap.get("data") or {}
            action = src_snap.get("action")
            if action == "repointed" and surviving is not None:
                moved_src = (
                    db.query(UserGameSource)
                    .filter_by(
                        user_game_id=surviving.id,
                        platform=src_data["platform"],
                        format=src_data.get("format", "digital"),
                    )
                    .first()
                )
                if moved_src is not None:
                    moved_src.user_game_id = restored_ug.id
                    db.flush()
                    db.refresh(surviving)
                else:
                    db.add(UserGameSource(**_restore_source_kwargs(src_data, restored_ug.id)))
            elif action == "merged_deleted":
                clash_id = src_snap.get("clash_source_id")
                clash_src = db.get(UserGameSource, clash_id) if clash_id is not None else None
                if clash_src is not None:
                    for field, delta in (src_snap.get("clash_gap_fills") or {}).items():
                        is_dt = field in _DATETIME_SOURCE_COLUMNS
                        if _values_equal(getattr(clash_src, field, None), delta["after"], is_datetime=is_dt):
                            setattr(clash_src, field, _deserialize_value(delta["before"], is_datetime=is_dt))
                db.add(UserGameSource(**_restore_source_kwargs(src_data, restored_ug.id)))

        db.flush()
        if surviving is not None:
            for field, delta in (ug_snap.get("surviving_changes") or {}).items():
                is_dt = field in _DATETIME_USER_GAME_COLUMNS
                if _values_equal(getattr(surviving, field, None), delta["after"], is_datetime=is_dt):
                    setattr(surviving, field, _deserialize_value(delta["before"], is_datetime=is_dt))
            db.flush()
            library_rollup.recompute(db, surviving)
            if surviving.user_id == user_id:
                winner_ug_for_user = surviving

        library_rollup.recompute(db, restored_ug)
        if restored_ug.user_id == user_id:
            restored_ug_for_user = restored_ug

    if winner_ug_for_user is None:
        winner_ug_for_user = (
            db.query(UserGame).filter_by(user_id=user_id, game_id=winner.id).first()
        )
    if restored_ug_for_user is None:
        restored_ug_for_user = (
            db.query(UserGame).filter_by(user_id=user_id, game_id=restored_game.id).first()
        )

    # 5. Move back recorded child rows.
    _restore_repointed_children(
        db,
        winner_id=winner.id,
        restored_id=restored_game.id,
        children=snapshot.get("repointed_children") or {},
    )

    # 6. Roll back winner gap-fills only where still matching copied values.
    for field, delta in (snapshot.get("winner_gap_fills") or {}).items():
        is_dt = field in _DATETIME_GAME_COLUMNS
        if _values_equal(getattr(winner, field, None), delta["after"], is_datetime=is_dt):
            setattr(winner, field, _deserialize_value(delta["before"], is_datetime=is_dt))

    # 7. Stamp undone_at.
    undone_at = datetime.now(timezone.utc)
    record.undone_at = undone_at
    db.flush()

    logger.info(
        "Undid merge %s: restored game %s (%r) from winner %s (%r)",
        record.id, restored_game.id, restored_game.name, winner.id, winner.name,
    )
    return UndoMergeResult(
        merge_id=record.id,
        restored_user_game=restored_ug_for_user,
        winner_user_game=winner_ug_for_user,
        undone_at=undone_at,
    )
