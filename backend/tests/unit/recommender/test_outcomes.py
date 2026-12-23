"""
Unit tests for recommendation outcome evaluation (specs/enhanced-recommendations.md Phase 5).

An outcome is what the user actually did with a recommended game after it was
delivered: did they play it within 7 days, did they finish it within 30 days.
A window that has not closed yet is "not known" (None), never False, so a
recent recommendation is never counted as a miss.
"""
from datetime import datetime, timedelta, timezone

from recommender.outcomes import (
    FINISHED_WINDOW_DAYS,
    PLAYED_WINDOW_DAYS,
    evaluate_outcome,
)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _days(n: float) -> datetime:
    return T0 + timedelta(days=n)


def test_windows_are_seven_and_thirty_days():
    assert PLAYED_WINDOW_DAYS == 7
    assert FINISHED_WINDOW_DAYS == 30


def test_open_windows_are_unknown_not_false():
    result = evaluate_outcome(T0, _days(3), last_played=None, completed_at=None,
                              status="backlog", status_updated_at=None)
    assert result.played_within_7d is None
    assert result.finished_within_30d is None


def test_played_inside_window_is_known_as_soon_as_it_happens():
    result = evaluate_outcome(T0, _days(3), last_played=_days(2), completed_at=None,
                              status="playing", status_updated_at=None)
    assert result.played_within_7d is True
    assert result.finished_within_30d is None


def test_closed_window_without_play_is_false():
    result = evaluate_outcome(T0, _days(8), last_played=None, completed_at=None,
                              status="backlog", status_updated_at=None)
    assert result.played_within_7d is False
    assert result.finished_within_30d is None


def test_play_before_delivery_does_not_count():
    result = evaluate_outcome(T0, _days(8), last_played=_days(-2), completed_at=None,
                              status="backlog", status_updated_at=None)
    assert result.played_within_7d is False


def test_play_after_the_window_does_not_count_as_played_in_7d():
    result = evaluate_outcome(T0, _days(20), last_played=_days(10), completed_at=None,
                              status="playing", status_updated_at=None)
    assert result.played_within_7d is False


def test_finished_by_completion_date():
    result = evaluate_outcome(T0, _days(31), last_played=_days(5), completed_at=_days(20),
                              status="played", status_updated_at=None)
    assert result.finished_within_30d is True


def test_finished_by_status_change_to_played():
    result = evaluate_outcome(T0, _days(31), last_played=_days(5), completed_at=None,
                              status="played", status_updated_at=_days(12))
    assert result.finished_within_30d is True


def test_status_played_set_before_delivery_is_not_a_finish():
    result = evaluate_outcome(T0, _days(31), last_played=None, completed_at=None,
                              status="played", status_updated_at=_days(-5))
    assert result.finished_within_30d is False


def test_closed_finish_window_without_finish_is_false():
    result = evaluate_outcome(T0, _days(31), last_played=_days(2), completed_at=None,
                              status="playing", status_updated_at=None)
    assert result.finished_within_30d is False


def test_naive_datetimes_are_treated_as_utc():
    result = evaluate_outcome(T0.replace(tzinfo=None), _days(8),
                              last_played=_days(1).replace(tzinfo=None), completed_at=None,
                              status="playing", status_updated_at=None)
    assert result.played_within_7d is True


def test_is_complete_once_both_windows_are_known():
    open_ = evaluate_outcome(T0, _days(3), None, None, "backlog", None)
    done = evaluate_outcome(T0, _days(31), None, None, "backlog", None)
    assert open_.is_complete is False
    assert done.is_complete is True


def test_play_exactly_on_the_seven_day_boundary_counts():
    result = evaluate_outcome(T0, _days(8), last_played=_days(7), completed_at=None,
                              status="playing", status_updated_at=None)
    assert result.played_within_7d is True


def test_play_just_after_the_boundary_does_not_count():
    result = evaluate_outcome(T0, _days(8), last_played=_days(7) + timedelta(seconds=1), completed_at=None,
                              status="playing", status_updated_at=None)
    assert result.played_within_7d is False
