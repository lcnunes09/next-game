"""Calibration keeps chat picks apart from Discover's
(specs/enhanced-recommendations.md 5b, specs/grounded-chat-picks.md section 6).

Chat picks use the same ranker and strength, but the answers are often gift
ideas, so "played within 7 days" would count a present as a miss and pull
Discover's curve down. The saved curve therefore uses Discover rows only by
default; the report shows both groups and the two together, so the choice can
be made on real numbers.
"""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from models import ModelPerformance, RecommendationOutcome
from services import outcome_tracking
from tests.conftest import make_game, make_recommendation_delivered, make_user

NOW = datetime(2026, 3, 1, tzinfo=timezone.utc)


def _outcome(db, user, strength, played, i, context):
    game = make_game(db, steam_appid=2000 + i, name=f"S{i}")
    delivered = make_recommendation_delivered(db, user, game, context=context)
    delivered.strength_score = strength
    db.add(RecommendationOutcome(delivered_id=delivered.id, user_id=user.id, game_id=game.id,
                                 played_within_7d=played, finished_within_30d=None, measured_at=NOW))
    db.commit()


def _fill(db, user):
    """Discover: 80 plays at 80 and 20 never plays. Chat: all 20 at 80 never played (gifts)."""
    i = 0
    for _ in range(10):
        _outcome(db, user, 80.0, True, i, None); i += 1
    for _ in range(10):
        _outcome(db, user, 20.0, False, i, None); i += 1
    for _ in range(10):
        _outcome(db, user, 80.0, False, i, "chat"); i += 1


def test_the_saved_curve_uses_discover_rows_only_by_default(db: Session):
    user = make_user(db)
    _fill(db, user)
    result = outcome_tracking.calibrate(db, user.id, min_samples=10)
    assert result["status"] == "fitted" and result["sample_count"] == 20
    row = db.query(ModelPerformance).one()
    assert row.sample_count == 20
    from recommender.calibration import CalibrationCurve
    assert CalibrationCurve.from_json(row.calibration_curve).predict(80.0) == 1.0


def test_including_chat_rows_is_an_explicit_choice(db: Session):
    user = make_user(db)
    _fill(db, user)
    result = outcome_tracking.calibrate(db, user.id, min_samples=10, include_chat=True)
    assert result["sample_count"] == 30 and result["included_chat"] is True
    from recommender.calibration import CalibrationCurve
    assert CalibrationCurve.from_json(db.query(ModelPerformance).one().calibration_curve).predict(80.0) == 0.5


def test_the_report_shows_discover_chat_and_all_together(db: Session):
    user = make_user(db)
    _fill(db, user)
    breakdown = outcome_tracking.calibrate(db, user.id, min_samples=10)["breakdown"]
    assert breakdown["discover"]["sample_count"] == 20 and breakdown["discover"]["hit_rate"] == 0.5
    assert breakdown["chat"]["sample_count"] == 10 and breakdown["chat"]["hit_rate"] == 0.0
    assert breakdown["all"]["sample_count"] == 30 and round(breakdown["all"]["hit_rate"], 3) == 0.333
    for group in breakdown.values():
        assert "raw_ece" in group


def test_the_report_is_given_even_when_there_is_too_little_data_to_fit(db: Session):
    user = make_user(db)
    _outcome(db, user, 80.0, True, 0, "chat")
    result = outcome_tracking.calibrate(db, user.id, min_samples=10)
    assert result["status"] == "insufficient_data"
    assert result["breakdown"]["chat"]["sample_count"] == 1 and result["breakdown"]["discover"]["sample_count"] == 0
    assert db.query(ModelPerformance).count() == 0


def test_a_fit_with_chat_rows_is_stored_under_its_own_metric_name(db: Session):
    """So a reader of the latest row can never mix the two kinds of curve."""
    user = make_user(db)
    _fill(db, user)
    outcome_tracking.calibrate(db, user.id, min_samples=10)
    outcome_tracking.calibrate(db, user.id, min_samples=10, include_chat=True)
    names = [r.metric_name for r in db.query(ModelPerformance).order_by(ModelPerformance.id).all()]
    assert names == [outcome_tracking.CALIBRATION_METRIC, outcome_tracking.CALIBRATION_METRIC_WITH_CHAT]
    assert outcome_tracking.CALIBRATION_METRIC != outcome_tracking.CALIBRATION_METRIC_WITH_CHAT
