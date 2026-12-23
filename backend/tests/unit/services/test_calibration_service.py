"""
Tests for the calibration service (enhanced-recommendations Phase 5b):
snapshotting strength at delivery and fitting a calibration from outcomes.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from models import ModelPerformance, RecommendationDelivered, RecommendationOutcome
from services import outcome_tracking
from tests.conftest import make_game, make_recommendation_delivered, make_user

NOW = datetime(2026, 3, 1, tzinfo=timezone.utc)


def test_strength_is_stored_once_and_never_overwritten(db: Session):
    user = make_user(db)
    delivered = make_recommendation_delivered(db, user, make_game(db, steam_appid=1, name="A"))

    outcome_tracking.record_strength_scores(db, {delivered.id: 72.0})
    outcome_tracking.record_strength_scores(db, {delivered.id: 10.0})

    db.refresh(delivered)
    assert delivered.strength_score == 72.0


def test_existing_rows_have_no_strength(db: Session):
    user = make_user(db)
    delivered = make_recommendation_delivered(db, user, make_game(db, steam_appid=2, name="B"))
    assert delivered.strength_score is None


def _outcome(db, user, strength, played, i):
    game = make_game(db, steam_appid=1000 + i, name=f"G{i}")
    delivered = make_recommendation_delivered(db, user, game)
    delivered.strength_score = strength
    db.add(RecommendationOutcome(
        delivered_id=delivered.id, user_id=user.id, game_id=game.id,
        played_within_7d=played, finished_within_30d=None, measured_at=NOW,
    ))
    db.commit()


def test_calibrate_skips_when_too_few_samples(db: Session):
    user = make_user(db)
    _outcome(db, user, 80.0, True, 0)

    result = outcome_tracking.calibrate(db, user.id, min_samples=10)

    assert result["status"] == "insufficient_data"
    assert db.query(ModelPerformance).count() == 0


def test_calibrate_ignores_rows_without_a_stored_strength(db: Session):
    user = make_user(db)
    for i in range(12):
        _outcome(db, user, None, True, i)

    result = outcome_tracking.calibrate(db, user.id, min_samples=10)

    assert result["status"] == "insufficient_data"


def test_calibrate_stores_a_performance_row_with_curve_and_error(db: Session):
    user = make_user(db)
    for i in range(10):
        _outcome(db, user, 20.0, False, i)
    for i in range(10, 20):
        _outcome(db, user, 80.0, True, i)

    result = outcome_tracking.calibrate(db, user.id, min_samples=10)

    assert result["status"] == "fitted"
    row = db.query(ModelPerformance).one()
    assert row.user_id == user.id
    assert row.sample_count == 20
    assert row.metric_name == "strength_calibration_played_7d"
    assert row.calibration_curve
    assert 0.0 <= row.ece <= 1.0


def test_a_failed_save_is_logged_as_an_error_and_does_not_raise(db: Session, caplog, monkeypatch):
    import logging

    user = make_user(db)
    delivered = make_recommendation_delivered(db, user, make_game(db, steam_appid=3, name="C"))
    monkeypatch.setattr(db, "commit", lambda: (_ for _ in ()).throw(RuntimeError("boom")))

    with caplog.at_level(logging.ERROR):
        outcome_tracking.record_strength_scores(db, {delivered.id: 50.0})

    assert any(r.levelno == logging.ERROR and "calibration will miss" in r.message for r in caplog.records)
