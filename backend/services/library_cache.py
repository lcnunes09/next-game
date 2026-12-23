"""
One place for "a user's library changed, drop every cache built from it".

Stats, Patterns, Discover (with New and Upcoming Releases) and Continue
Playing are all rebuilt from the same library rows. Each used to be cleared
by whichever call site remembered it, so a path that cleared some left the
rest serving answers up to 30 minutes old. Every code path that changes
library rows calls `library_changed` instead of naming individual caches, so
a new cache only has to be added here.

A cache is an optimisation: failing to clear one (Redis down, a bad key) is
logged and skipped, and never turns a finished sync or save into a failure.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable

logger = logging.getLogger(__name__)


def _clear_stats(user_id: int) -> None:
    from api.stats import _invalidate

    _invalidate(user_id)


def _clear_discover(user_id: int) -> None:
    from api.recommendations import invalidate_discover_batches

    invalidate_discover_batches(user_id)


def _clear_continue_playing(user_id: int) -> None:
    from api.recommendations import invalidate_continue_playing_batch

    invalidate_continue_playing_batch(user_id)


_CLEARERS = (_clear_stats, _clear_discover, _clear_continue_playing)


def library_changed(user_id: int) -> None:
    """Drop every cache derived from this user's library. Never raises."""
    for clear in _CLEARERS:
        try:
            clear(user_id)
        except Exception:  # noqa: BLE001 — a cache must never fail the caller
            logger.warning("Could not clear %s for user %s", clear.__name__, user_id, exc_info=True)


def library_changed_for_users(user_ids: Iterable[int | None]) -> None:
    """`library_changed` for each distinct user, ignoring missing ids."""
    for user_id in {uid for uid in user_ids if uid is not None}:
        library_changed(user_id)
