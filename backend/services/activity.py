"""
Derived Actively Playing flag and opt-in Auto-Pause logic (see specs/active-status.md).

Actively Playing is always computed at read time from `last_played` and never
stored, so changing `active_window_days` takes effect immediately and no expiry
job is needed. Auto-pause is opt-in (off by default for new installs/forks) and
always leaves `status_locked = False` on games it pauses, so resuming a game or
disabling auto-pause restores them cleanly without touching manual locks.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from sqlalchemy.orm import Session

from models import UserGame, UserProfile
from services.library_rollup import compute_auto_status

DEFAULT_ACTIVE_WINDOW_DAYS = 7
MIN_ACTIVE_WINDOW_DAYS = 1
MAX_ACTIVE_WINDOW_DAYS = 90

DEFAULT_AUTO_PAUSE_MONTHS = 2
MIN_AUTO_PAUSE_MONTHS = 1
MAX_AUTO_PAUSE_MONTHS = 24

DAYS_PER_MONTH = 30


@dataclass(frozen=True)
class ActivitySettings:
    auto_pause_enabled: bool = False
    auto_pause_months: int = DEFAULT_AUTO_PAUSE_MONTHS
    auto_pause_require_other_game: bool = True
    active_window_days: int = DEFAULT_ACTIVE_WINDOW_DAYS


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Treat naive DB timestamps as UTC so comparisons never raise TypeError."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _clamp(value: Optional[int], lo: int, hi: int, default: int) -> int:
    if value is None:
        return default
    return max(lo, min(hi, int(value)))


def settings_for_profile(profile: Optional[UserProfile]) -> ActivitySettings:
    if profile is None:
        return ActivitySettings()
    return ActivitySettings(
        auto_pause_enabled=bool(profile.auto_pause_enabled),
        auto_pause_months=_clamp(
            profile.auto_pause_months,
            MIN_AUTO_PAUSE_MONTHS,
            MAX_AUTO_PAUSE_MONTHS,
            DEFAULT_AUTO_PAUSE_MONTHS,
        ),
        auto_pause_require_other_game=bool(profile.auto_pause_require_other_game),
        active_window_days=_clamp(
            profile.active_window_days,
            MIN_ACTIVE_WINDOW_DAYS,
            MAX_ACTIVE_WINDOW_DAYS,
            DEFAULT_ACTIVE_WINDOW_DAYS,
        ),
    )


def load_settings(db: Session, user_id: int) -> ActivitySettings:
    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()
    return settings_for_profile(profile)


def is_active(
    last_played: Optional[datetime],
    *,
    window_days: int = DEFAULT_ACTIVE_WINDOW_DAYS,
    now: Optional[datetime] = None,
) -> bool:
    lp = _as_utc(last_played)
    if lp is None:
        return False
    now_utc = _as_utc(now) or datetime.now(timezone.utc)
    return (now_utc - lp) <= timedelta(days=window_days)


def is_skipped_no_date(ug: UserGame, settings: ActivitySettings) -> bool:
    """True when auto-pause is enabled but left this playing game untouched due to missing last_played."""
    return (
        settings.auto_pause_enabled
        and not ug.hidden
        and not ug.status_locked
        and ug.status == "playing"
        and ug.last_played is None
    )


def _pause_cutoff(months: int, now: Optional[datetime] = None) -> datetime:
    now_utc = _as_utc(now) or datetime.now(timezone.utc)
    return now_utc - timedelta(days=months * DAYS_PER_MONTH)


def has_recent_game(
    rows: Sequence[UserGame],
    *,
    months: int,
    now: Optional[datetime] = None,
) -> bool:
    """Whether any non-hidden game was played within the last `months` window."""
    cutoff = _pause_cutoff(months, now)
    for ug in rows:
        if ug.hidden:
            continue
        lp = _as_utc(ug.last_played)
        if lp is not None and lp >= cutoff:
            return True
    return False


def should_auto_pause(
    ug: UserGame,
    *,
    settings: ActivitySettings,
    has_other_recent: bool,
    now: Optional[datetime] = None,
) -> bool:
    """
    A candidate is only paused when auto-pause is enabled, the row is visible,
    unlocked, currently `playing`, carries a real `last_played` older than the
    pause cutoff, and (when configured) another game was played in that window.
    """
    if not settings.auto_pause_enabled:
        return False
    if ug.hidden or ug.status_locked or ug.status != "playing":
        return False
    lp = _as_utc(ug.last_played)
    if lp is None:
        return False
    if settings.auto_pause_require_other_game and not has_other_recent:
        return False
    return lp < _pause_cutoff(settings.auto_pause_months, now)


def _auto_status_for_row(ug: UserGame) -> str:
    return compute_auto_status(
        ug.playtime_minutes or 0,
        int(ug.achievement_count or 0),
        int(ug.achievement_unlocked or 0),
        float(ug.achievement_score or 0.0),
        has_last_played_signal=ug.last_played is not None,
    )


def _should_resume_auto_paused(
    ug: UserGame,
    *,
    settings: ActivitySettings,
    has_other_recent: bool,
    cutoff: datetime,
) -> bool:
    if ug.hidden or ug.status_locked or ug.status != "paused":
        return False
    if not settings.auto_pause_enabled:
        return True
    if settings.auto_pause_require_other_game and not has_other_recent:
        return True
    lp = _as_utc(ug.last_played)
    return lp is not None and lp >= cutoff


def apply_auto_pause(
    db: Session,
    user_id: int,
    *,
    settings: Optional[ActivitySettings] = None,
    now: Optional[datetime] = None,
) -> dict[str, int]:
    """
    Reconcile unlocked `playing` and auto-paused rows against the user's
    settings. Keeps `status_locked = False` on auto-paused rows so resuming
    play or disabling the feature restores them cleanly.
    """
    cfg = settings if settings is not None else load_settings(db, user_id)
    now_utc = _as_utc(now) or datetime.now(timezone.utc)
    cutoff = _pause_cutoff(cfg.auto_pause_months, now_utc)

    rows = (
        db.query(UserGame)
        .filter(UserGame.user_id == user_id, UserGame.hidden.is_(False))
        .all()
    )
    has_other_recent = has_recent_game(rows, months=cfg.auto_pause_months, now=now_utc) if cfg.auto_pause_enabled else False

    paused = 0
    resumed = 0
    skipped_no_date = 0

    for ug in rows:
        if ug.status_locked:
            continue
        if cfg.auto_pause_enabled and ug.status == "playing":
            if ug.last_played is None:
                skipped_no_date += 1
            elif should_auto_pause(ug, settings=cfg, has_other_recent=has_other_recent, now=now_utc):
                ug.status = "paused"
                paused += 1
        elif _should_resume_auto_paused(ug, settings=cfg, has_other_recent=has_other_recent, cutoff=cutoff):
            restored = _auto_status_for_row(ug)
            if ug.status != restored:
                ug.status = restored
                resumed += 1

    if paused or resumed:
        db.flush()

    return {"paused": paused, "resumed": resumed, "skipped_no_date": skipped_no_date}


def run_daily_auto_pause(db: Session, *, now: Optional[datetime] = None) -> dict[str, int]:
    """Sweep every user who enabled auto-pause and invalidate caches when rows change."""
    from services.library_cache import library_changed

    profiles = (
        db.query(UserProfile)
        .filter(UserProfile.auto_pause_enabled.is_(True))
        .all()
    )
    total_paused = 0
    total_resumed = 0
    for profile in profiles:
        counts = apply_auto_pause(
            db,
            profile.user_id,
            settings=settings_for_profile(profile),
            now=now,
        )
        if counts["paused"] or counts["resumed"]:
            db.commit()
            library_changed(profile.user_id)
            total_paused += counts["paused"]
            total_resumed += counts["resumed"]
    return {
        "users_checked": len(profiles),
        "paused": total_paused,
        "resumed": total_resumed,
    }


def preview_auto_pause(
    db: Session,
    user_id: int,
    *,
    settings: ActivitySettings,
    now: Optional[datetime] = None,
) -> dict[str, int | bool]:
    """Read-only simulation of applying `settings` to the user's library."""
    now_utc = _as_utc(now) or datetime.now(timezone.utc)
    cutoff = _pause_cutoff(settings.auto_pause_months, now_utc)

    rows = (
        db.query(UserGame)
        .filter(UserGame.user_id == user_id, UserGame.hidden.is_(False))
        .all()
    )
    has_other_recent = has_recent_game(rows, months=settings.auto_pause_months, now=now_utc)

    would_pause = 0
    would_resume = 0
    skipped_no_date = 0
    active_count = 0

    for ug in rows:
        if is_active(ug.last_played, window_days=settings.active_window_days, now=now_utc):
            active_count += 1
        if ug.status_locked:
            continue
        if settings.auto_pause_enabled and ug.status == "playing":
            if ug.last_played is None:
                skipped_no_date += 1
            elif should_auto_pause(ug, settings=settings, has_other_recent=has_other_recent, now=now_utc):
                would_pause += 1
        elif _should_resume_auto_paused(ug, settings=settings, has_other_recent=has_other_recent, cutoff=cutoff):
            if ug.status != _auto_status_for_row(ug):
                would_resume += 1

    return {
        "would_pause": would_pause,
        "would_resume": would_resume,
        "skipped_no_date": skipped_no_date,
        "active_count": active_count,
        "has_recent_other_game": has_other_recent,
    }


def attach_activity_flags(
    db: Session,
    user_id: int,
    games: Sequence[UserGame],
    *,
    now: Optional[datetime] = None,
) -> None:
    """Attach transient `active` and `auto_pause_skipped_no_date` attrs for UserGameRead."""
    if not games:
        return
    cfg = load_settings(db, user_id)
    now_utc = _as_utc(now) or datetime.now(timezone.utc)
    for ug in games:
        ug.active = (
            False
            if ug.hidden
            else is_active(ug.last_played, window_days=cfg.active_window_days, now=now_utc)
        )
        ug.auto_pause_skipped_no_date = is_skipped_no_date(ug, cfg)
