"""
Unit tests for calibration (enhanced-recommendations Phase 5b): turning an
uncalibrated strength score (0-100) into the observed rate at which such
recommendations were played.
"""
import pytest

from recommender.calibration import (
    CalibrationCurve,
    expected_calibration_error,
    fit_calibration,
)


def test_fit_needs_a_minimum_number_of_samples():
    assert fit_calibration([(50.0, True)] * 3, min_samples=10) is None


def test_curve_is_monotonic_non_decreasing():
    # Higher strength observed to do worse in the middle: pooling must fix it.
    samples = [(10, False)] * 10 + [(40, True)] * 10 + [(60, False)] * 10 + [(90, True)] * 10
    curve = fit_calibration(samples, min_samples=10)
    values = [curve.predict(s) for s in (10, 40, 60, 90)]
    assert values == sorted(values)


def test_predict_matches_observed_rate_for_a_clean_split():
    samples = [(20, False)] * 20 + [(80, True)] * 20
    curve = fit_calibration(samples, min_samples=10)
    assert curve.predict(20) == pytest.approx(0.0)
    assert curve.predict(80) == pytest.approx(1.0)


def test_predict_is_clamped_outside_the_fitted_range():
    samples = [(20, False)] * 20 + [(80, True)] * 20
    curve = fit_calibration(samples, min_samples=10)
    assert curve.predict(0) == curve.predict(20)
    assert curve.predict(100) == curve.predict(80)


def test_predict_interpolates_between_points():
    curve = CalibrationCurve(points=[(0.0, 0.0), (100.0, 1.0)])
    assert curve.predict(50) == pytest.approx(0.5)


def test_curve_round_trips_through_json():
    curve = CalibrationCurve(points=[(10.0, 0.1), (90.0, 0.7)])
    assert CalibrationCurve.from_json(curve.to_json()).points == curve.points


def test_ece_is_zero_for_perfectly_calibrated_predictions():
    samples = [(0.5, True)] * 5 + [(0.5, False)] * 5
    assert expected_calibration_error(samples, bins=2) == pytest.approx(0.0)


def test_ece_is_large_for_overconfident_predictions():
    samples = [(0.9, False)] * 10
    assert expected_calibration_error(samples, bins=5) == pytest.approx(0.9)


def test_ece_of_nothing_is_zero():
    assert expected_calibration_error([], bins=5) == 0.0
