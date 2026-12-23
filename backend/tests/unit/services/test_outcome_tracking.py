"""
Tests for services/outcome_tracking.py — turning delivered recommendations
into stored outcomes (specs/enhanced-recommendations.md Phase 5).
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from models import RecommendationOutcome
from services import outcome_tracking
from tests.conftest import make_game, make_recommendation_delivered, make_user, make_user_game

NOW = datetime(2026, 3, 1, tzinfo=timezone.utc)


def _deliver(db, user, game, days_ago):
    row = make_recommendation_delivered(db, user, game)
    row.delivered_at = NOW - timedelta(days=days_ago)
    db.commit()
    return row


def test_played_game_is_recorded_as_played(db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=1, name="A")
    delivered = _deliver(db, user, game, days_ago=10)
    make_user_game(db, user, game, status="playing", last_played=NOW - timedelta(days=8))

    outcome_tracking.measure_outcomes(db, now=NOW)

    row = db.query(RecommendationOutcome).filter_by(delivered_id=delivered.id).one()
    assert row.played_within_7d is True
    assert row.finished_within_30d is None
    assert row.user_id == user.id and row.game_id == game.id


def test_game_not_in_library_counts_as_not_played_once_window_closed(db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=2, name="B")
    delivered = _deliver(db, user, game, days_ago=10)

    outcome_tracking.measure_outcomes(db, now=NOW)

    row = db.query(RecommendationOutcome).filter_by(delivered_id=delivered.id).one()
    assert row.played_within_7d is False


def test_fresh_delivery_has_no_decision_and_is_not_stored(db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=3, name="C")
    _deliver(db, user, game, days_ago=1)

    summary = outcome_tracking.measure_outcomes(db, now=NOW)

    assert db.query(RecommendationOutcome).count() == 0
    assert summary["measured"] == 0


def test_measuring_twice_updates_the_same_row(db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=4, name="D")
    delivered = _deliver(db, user, game, days_ago=10)
    outcome_tracking.measure_outcomes(db, now=NOW)

    ug = make_user_game(db, user, game, status="played")
    ug.status_updated_at = NOW - timedelta(days=1)
    db.commit()
    later = NOW + timedelta(days=25)
    outcome_tracking.measure_outcomes(db, now=later)

    rows = db.query(RecommendationOutcome).filter_by(delivered_id=delivered.id).all()
    assert len(rows) == 1
    assert rows[0].finished_within_30d is True


def test_complete_outcomes_are_not_measured_again(db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=5, name="E")
    _deliver(db, user, game, days_ago=40)
    outcome_tracking.measure_outcomes(db, now=NOW)

    summary = outcome_tracking.measure_outcomes(db, now=NOW)

    assert summary["measured"] == 0


def test_scoped_to_one_user(db: Session):
    one = make_user(db, steam_id="76561198000000011", name="One")
    two = make_user(db, steam_id="76561198000000012", name="Two")
    game = make_game(db, steam_appid=6, name="F")
    _deliver(db, one, game, days_ago=10)
    _deliver(db, two, game, days_ago=10)

    outcome_tracking.measure_outcomes(db, now=NOW, user_id=one.id)

    assert db.query(RecommendationOutcome).filter_by(user_id=two.id).count() == 0


def test_stats_report_rates_over_decided_rows_only(db: Session):
    user = make_user(db)
    for i, played in enumerate([True, True, False]):
        game = make_game(db, steam_appid=100 + i, name=f"G{i}")
        _deliver(db, user, game, days_ago=10)
        if played:
            make_user_game(db, user, game, status="playing", last_played=NOW - timedelta(days=9))
    outcome_tracking.measure_outcomes(db, now=NOW)

    stats = outcome_tracking.outcome_stats(db, user.id)

    assert stats["played_7d_decided"] == 3
    assert stats["played_7d_count"] == 2
    assert round(stats["played_7d_rate"], 2) == 0.67
    assert stats["finished_30d_decided"] == 0
    assert stats["finished_30d_rate"] is None


def test_positive_outcome_game_ids_only_returns_games_that_were_played_or_finished(db: Session):
    from models import RecommendationOutcome

    user = make_user(db)
    expected = set()
    for i, (played, finished) in enumerate([(True, None), (None, True), (False, False), (None, None)]):
        game = make_game(db, steam_appid=500 + i, name=f"P{i}")
        delivered = make_recommendation_delivered(db, user, game)
        db.add(RecommendationOutcome(delivered_id=delivered.id, user_id=user.id, game_id=game.id,
                                     played_within_7d=played, finished_within_30d=finished))
        if played or finished:
            expected.add(game.id)
    db.commit()

    assert outcome_tracking.positive_outcome_game_ids(db, user.id) == expected
