"""
Turning per-platform evidence into one library entry.

``user_game_sources`` is the source of truth: each platform writes what it knows
about a game there. The aggregate columns on ``user_games`` — playtime,
achievements, status — are **derived** from those rows by :func:`recompute` and
must never be written directly. That keeps one fact in one place while leaving
the recommender free to read ``user_games`` in bulk, which is what it does in 66
places.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from models import UserGame, UserGameSource

logger = logging.getLogger(__name__)


def compute_auto_status(
    minutes: int,
    ach_total: int,
    ach_unlocked: int,
    ach_score: float,
    *,
    has_last_played_signal: bool,
) -> str:
    """
    Derive backlog | playing | played from playtime, achievements and last-played.

    Zero playtime does not mean untouched. Steam reports 0 for offline and Deck
    play, and some Xbox titles expose no playtime at all — in both cases a
    last-played timestamp or an unlocked achievement proves the game was played.
    """
    if minutes > 0:
        if ach_total > 0 and ach_score == 100.0:
            return "played"
        return "playing"
    if not (has_last_played_signal or ach_unlocked > 0):
        return "backlog"
    if ach_total > 0 and ach_score == 100.0:
        return "played"
    return "playing"


def upsert_source(
    db: Session,
    user_game: UserGame,
    platform: str,
    *,
    format: str = "digital",
    platform_game_id: Optional[str] = None,
    playtime_minutes: Optional[int] = None,
    last_played: Optional[datetime] = None,
    achievements_unlocked: Optional[int] = None,
    achievements_total: Optional[int] = None,
    completion_pct: Optional[float] = None,
    points_earned: Optional[int] = None,
    points_total: Optional[int] = None,
    platform_extra: Optional[dict] = None,
) -> UserGameSource:
    """
    Record what one platform knows about one of the user's games.

    format defaults to "digital" because no sync provider can report
    anything else on its own — a caller only ever passes "physical" for a
    manually-added or manually-corrected entry (see UserGameSource.format's
    own docstring). Without real external evidence, `(platform, format)` is
    the only key available, so that's what a manual add is matched on — a
    physical and a digital copy recorded by hand land in two rows, not one
    overwriting the other.

    A real `platform_game_id` is stronger evidence than that and takes
    priority when given: the same id on the same platform is the same
    real save/achievement list regardless of which format label it's
    filed under, so a sync is matched to whichever row already carries
    that id first, before falling back to `(platform, format)`. Without
    this, correcting a synced row's format by hand (there is no evidence
    a sync itself can correct it from) orphans it from that id — the next
    sync, still reporting the format it always defaults to, finds no row
    at the old `(platform, format)` key and creates a second one instead
    of updating the first. Both then carry the same id and the same real
    progress, and recompute()'s sum below silently doubles it.
    """
    source = None
    if platform_game_id is not None:
        source = (
            db.query(UserGameSource)
            .filter(
                UserGameSource.user_game_id == user_game.id,
                UserGameSource.platform == platform,
                UserGameSource.platform_game_id == platform_game_id,
            )
            .first()
        )
    if source is None:
        # (user_game_id, platform, format) is itself unique at the database
        # level (uq_user_game_source_platform_format) — this slot can only
        # ever hold one row, so an id that doesn't match the row already
        # there updates it (see the loop below), the same as any other
        # field a fresh sync reports differently from what's stored.
        source = (
            db.query(UserGameSource)
            .filter(
                UserGameSource.user_game_id == user_game.id,
                UserGameSource.platform == platform,
                UserGameSource.format == format,
            )
            .first()
        )
    if source is None:
        source = UserGameSource(user_game_id=user_game.id, platform=platform, format=format)
        db.add(source)

    if platform_game_id is not None:
        source.platform_game_id = platform_game_id
    if playtime_minutes is not None:
        source.playtime_minutes = playtime_minutes
    if last_played is not None:
        source.last_played = last_played
    if achievements_unlocked is not None:
        source.achievements_unlocked = achievements_unlocked
    if achievements_total is not None:
        source.achievements_total = achievements_total
    if completion_pct is not None:
        source.completion_pct = completion_pct
    if points_earned is not None:
        source.points_earned = points_earned
    if points_total is not None:
        source.points_total = points_total
    if platform_extra is not None:
        source.platform_extra = {**(source.platform_extra or {}), **platform_extra}

    source.synced_at = datetime.now(timezone.utc)
    db.flush()
    return source


def _has_played_evidence(sources) -> bool:
    """
    Whether anything proves the user actually played this, not merely opened it.

    A last-played timestamp is not proof on its own. Xbox stamps one the moment
    a title is launched, and it is present on *every* title an account has ever
    opened — on a real library, 24 of 24 — so treating it as evidence marks the
    whole library as played and tells the recommender the user engaged with
    games they bounced off in a minute.

    Steam is different, and the difference is already in the data: it tracks
    playtime reliably, so a *known* zero alongside a last-played date means a
    short or offline session that really happened. An unknown (null) playtime
    proves nothing either way.
    """
    for source in sources:
        if (source.playtime_minutes or 0) > 0:
            return True
        if (source.achievements_unlocked or 0) > 0:
            return True
        if source.playtime_minutes == 0 and source.last_played is not None:
            return True
    return False


def _latest_last_played(values: list[datetime]) -> Optional[datetime]:
    """
    The column is naive (Postgres TIMESTAMP WITHOUT TIME ZONE; every value
    here is really UTC regardless), but a source touched earlier in this
    same session can still carry an in-memory tz-aware value (e.g. Steam's
    datetime.fromtimestamp(..., tz=timezone.utc)) alongside a sibling
    source's already-persisted, naive one — plain max() on a mixed list
    raises TypeError. Compares on a naive key; returns the real value
    unchanged.
    """
    if not values:
        return None
    return max(values, key=lambda d: d.replace(tzinfo=None) if d.tzinfo else d)


def recompute(db: Session, user_game: UserGame) -> UserGame:
    """
    Rebuild a library entry's aggregates from its sources.

    Called after any source changes. Status is left alone when the user has set
    it by hand — status_locked exists precisely so a sync cannot override that.
    """
    sources = (
        db.query(UserGameSource)
        .filter(UserGameSource.user_game_id == user_game.id)
        .all()
    )
    if not sources:
        return user_game

    # A null playtime means "played, duration unknown" — it must not drag the
    # total down, but it must not read as zero minutes played either.
    known = [s.playtime_minutes for s in sources if s.playtime_minutes is not None]
    user_game.playtime_minutes = sum(known) if known else 0

    user_game.playtime_2weeks = sum(
        int((s.platform_extra or {}).get("playtime_2weeks") or 0) for s in sources
    )

    last_played = [s.last_played for s in sources if s.last_played is not None]
    user_game.last_played = _latest_last_played(last_played) or user_game.last_played

    user_game.achievement_count = sum(s.achievements_total or 0 for s in sources)
    user_game.achievement_unlocked = sum(s.achievements_unlocked or 0 for s in sources)

    # Weight each platform's completion by how many achievements it contributes,
    # so one source reproduces its own percentage exactly.
    weighted = sum((s.completion_pct or 0.0) * (s.achievements_total or 0) for s in sources)
    total = user_game.achievement_count
    user_game.achievement_score = round(weighted / total, 4) if total else 0.0

    if not user_game.status_locked:
        user_game.status = compute_auto_status(
            user_game.playtime_minutes or 0,
            int(user_game.achievement_count or 0),
            int(user_game.achievement_unlocked or 0),
            float(user_game.achievement_score or 0.0),
            has_last_played_signal=_has_played_evidence(sources),
        )

    db.flush()
    return user_game
