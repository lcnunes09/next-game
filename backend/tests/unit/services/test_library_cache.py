"""
One place that says "this user's library changed, drop every cache built from it".

The caches are Stats, Patterns, Discover (with New and Upcoming Releases) and
Continue Playing. Each is rebuilt from the same library rows, so a change that
clears only some of them leaves the others serving stale answers.
"""
from unittest.mock import patch

from services import library_cache


def test_clears_every_library_derived_cache():
    with (
        patch("api.stats._invalidate") as stats,
        patch("api.recommendations.invalidate_discover_batches") as discover,
        patch("api.recommendations.invalidate_continue_playing_batch") as playing,
    ):
        library_cache.library_changed(7)

    stats.assert_called_once_with(7)
    discover.assert_called_once_with(7)
    playing.assert_called_once_with(7)


def test_one_failing_cache_does_not_stop_the_others_or_raise():
    with (
        patch("api.stats._invalidate", side_effect=RuntimeError("redis down")),
        patch("api.recommendations.invalidate_discover_batches", side_effect=RuntimeError("boom")),
        patch("api.recommendations.invalidate_continue_playing_batch") as playing,
    ):
        library_cache.library_changed(7)

    playing.assert_called_once_with(7)


def test_several_users_are_each_cleared_once():
    with (
        patch("api.stats._invalidate") as stats,
        patch("api.recommendations.invalidate_discover_batches"),
        patch("api.recommendations.invalidate_continue_playing_batch"),
    ):
        library_cache.library_changed_for_users([3, 3, 5, None])

    assert sorted(c.args[0] for c in stats.call_args_list) == [3, 5]
