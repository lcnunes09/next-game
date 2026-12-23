"""
Outcome evaluation for delivered recommendations.

An outcome is what the user actually did with a recommended game after it was
delivered. Two questions are answered, each over its own time window:

- played within 7 days: the game was played after delivery, inside the window.
- finished within 30 days: the game reached 100% completion, or its status was
  set to "played", after delivery and inside the window.

A window that has not closed yet is unknown (None), never False, so a recent
recommendation is never counted as a miss. A positive result is known as soon
as it happens; a negative one only once the window has closed.

Pure functions only (no database access) so the rules are easy to test.
See specs/enhanced-recommendations.md Phase 5.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

PLAYED_WINDOW_DAYS = 7
FINISHED_WINDOW_DAYS = 30


@dataclass(frozen=True)
class OutcomeResult:
    played_within_7d: Optional[bool]
    finished_within_30d: Optional[bool]

    @property
    def is_complete(self) -> bool:
        """Both windows have a known answer, so measuring again changes nothing."""
        return self.played_within_7d is not None and self.finished_within_30d is not None


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """Treat naive datetimes as UTC (SQLite returns naive values)."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _within(moment: Optional[datetime], start: datetime, days: int) -> bool:
    moment = _aware(moment)
    return moment is not None and start < moment <= start + timedelta(days=days)


def _decide(happened: bool, window_closed: bool) -> Optional[bool]:
    if happened:
        return True
    return False if window_closed else None


def evaluate_outcome(
    delivered_at: datetime,
    now: datetime,
    last_played: Optional[datetime],
    completed_at: Optional[datetime],
    status: Optional[str],
    status_updated_at: Optional[datetime],
) -> OutcomeResult:
    delivered_at = _aware(delivered_at)
    now = _aware(now)
    elapsed = now - delivered_at

    played = _within(last_played, delivered_at, PLAYED_WINDOW_DAYS)
    finished = _within(completed_at, delivered_at, FINISHED_WINDOW_DAYS) or (
        status == "played" and _within(status_updated_at, delivered_at, FINISHED_WINDOW_DAYS)
    )
    return OutcomeResult(
        played_within_7d=_decide(played, elapsed > timedelta(days=PLAYED_WINDOW_DAYS)),
        finished_within_30d=_decide(finished, elapsed > timedelta(days=FINISHED_WINDOW_DAYS)),
    )
