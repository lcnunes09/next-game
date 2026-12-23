"""
Turn delivered recommendations into stored outcomes and summarise them.

Measures what users did after a recommendation was delivered (see
recommender/outcomes.py for the rules) and keeps one RecommendationOutcome row
per delivered item. Rows are only written once at least one question has an
answer, and re-measured until both are known.
See specs/enhanced-recommendations.md Phase 5.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import ModelPerformance, RecommendationDelivered, RecommendationOutcome, UserGame
from recommender.outcomes import evaluate_outcome

logger = logging.getLogger(__name__)


def measure_outcomes(db: Session, now: Optional[datetime] = None, user_id: Optional[int] = None) -> dict:
    """
    Measure every delivered recommendation whose outcome is not fully known yet.

    Returns {"measured": n} where n counts rows created or updated.

    Attribution note: a play is judged against each delivery separately, so if
    the same game was delivered more than once, one play inside several
    windows counts for each of those deliveries. Foreign keys to users and
    games behave like the older tracking tables: deleting a user or game that
    has outcome rows needs those rows removed first.
    """
    now = now or datetime.now(timezone.utc)

    query = db.query(RecommendationDelivered)
    if user_id is not None:
        query = query.filter(RecommendationDelivered.user_id == user_id)
    delivered_rows = query.all()
    if not delivered_rows:
        return {"measured": 0}

    existing = {
        row.delivered_id: row
        for row in db.query(RecommendationOutcome).filter(
            RecommendationOutcome.delivered_id.in_([d.id for d in delivered_rows])
        )
    }
    # One query for every library entry involved, instead of one per delivery.
    game_ids = {d.game_id for d in delivered_rows}
    user_ids = {d.user_id for d in delivered_rows}
    user_games = {
        (ug.user_id, ug.game_id): ug
        for ug in db.query(UserGame).filter(UserGame.user_id.in_(user_ids), UserGame.game_id.in_(game_ids))
    }

    measured = 0
    for delivered in delivered_rows:
        stored = existing.get(delivered.id)
        if stored is not None and stored.played_within_7d is not None and stored.finished_within_30d is not None:
            continue

        user_game = user_games.get((delivered.user_id, delivered.game_id))
        result = evaluate_outcome(
            delivered_at=delivered.delivered_at,
            now=now,
            last_played=user_game.last_played if user_game else None,
            completed_at=user_game.completed_at if user_game else None,
            status=user_game.status if user_game else None,
            status_updated_at=user_game.status_updated_at if user_game else None,
        )
        if result.played_within_7d is None and result.finished_within_30d is None:
            continue
        if (
            stored is not None
            and stored.played_within_7d == result.played_within_7d
            and stored.finished_within_30d == result.finished_within_30d
        ):
            continue

        if stored is None:
            stored = RecommendationOutcome(
                delivered_id=delivered.id, user_id=delivered.user_id, game_id=delivered.game_id
            )
            db.add(stored)
        stored.played_within_7d = result.played_within_7d
        stored.finished_within_30d = result.finished_within_30d
        stored.measured_at = now
        measured += 1

    db.commit()
    logger.info("Measured %d recommendation outcomes", measured)
    return {"measured": measured}


def _rate(rows, attribute: str) -> tuple[int, int, Optional[float]]:
    decided = [getattr(r, attribute) for r in rows if getattr(r, attribute) is not None]
    count = sum(1 for value in decided if value)
    return len(decided), count, (count / len(decided) if decided else None)


def outcome_stats(db: Session, user_id: int) -> dict:
    """Hit rates over decided outcomes only; open windows are excluded."""
    rows = db.query(RecommendationOutcome).filter(RecommendationOutcome.user_id == user_id).all()
    played_decided, played_count, played_rate = _rate(rows, "played_within_7d")
    finished_decided, finished_count, finished_rate = _rate(rows, "finished_within_30d")
    return {
        "played_7d_decided": played_decided,
        "played_7d_count": played_count,
        "played_7d_rate": played_rate,
        "finished_30d_decided": finished_decided,
        "finished_30d_count": finished_count,
        "finished_30d_rate": finished_rate,
    }


def record_strength_scores(db: Session, scores: dict[int, float]) -> None:
    """
    Save the strength each delivered item was shown with, keyed by delivered id.
    Written once: a row that already has a score keeps it, so a repeat view
    cannot rewrite what the user originally saw. Failures are logged, never raised,
    because this is bookkeeping and must not break the recommendation response.
    """
    if not scores:
        return
    try:
        rows = (
            db.query(RecommendationDelivered)
            .filter(RecommendationDelivered.id.in_(list(scores)), RecommendationDelivered.strength_score.is_(None))
            .all()
        )
        for row in rows:
            row.strength_score = scores[row.id]
        db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("Could not store strength scores for %d deliveries (calibration will miss them): %s", len(scores), exc)
        db.rollback()


CALIBRATION_METRIC = "strength_calibration_played_7d"


def calibrate(db: Session, user_id: int, min_samples: Optional[int] = None) -> dict:
    """
    Fit strength -> played-within-7-days calibration from stored outcomes and
    save it (with its error) as a new ModelPerformance row. Rows without a
    stored strength, or with an open window, are ignored.
    """
    from recommender.calibration import DEFAULT_MIN_SAMPLES, expected_calibration_error, fit_calibration

    min_samples = DEFAULT_MIN_SAMPLES if min_samples is None else min_samples
    pairs = (
        db.query(RecommendationDelivered.strength_score, RecommendationOutcome.played_within_7d)
        .join(RecommendationOutcome, RecommendationOutcome.delivered_id == RecommendationDelivered.id)
        .filter(
            RecommendationOutcome.user_id == user_id,
            RecommendationDelivered.strength_score.isnot(None),
            RecommendationOutcome.played_within_7d.isnot(None),
        )
        .all()
    )
    samples = [(float(strength), bool(played)) for strength, played in pairs]
    curve = fit_calibration(samples, min_samples=min_samples)
    if curve is None:
        return {"status": "insufficient_data", "sample_count": len(samples), "min_samples": min_samples}

    # Error of the raw score read as a probability vs. the fitted curve's reading.
    raw_ece = expected_calibration_error([(s / 100.0, o) for s, o in samples])
    calibrated_ece = expected_calibration_error([(curve.predict(s), o) for s, o in samples])
    db.add(ModelPerformance(
        user_id=user_id,
        metric_name=CALIBRATION_METRIC,
        sample_count=len(samples),
        ece=calibrated_ece,
        calibration_curve=curve.to_json(),
    ))
    db.commit()
    return {
        "status": "fitted",
        "sample_count": len(samples),
        "raw_ece": raw_ece,
        "calibrated_ece": calibrated_ece,
    }


def positive_outcome_game_ids(db: Session, user_id: int) -> set[int]:
    """
    Games this user went on to play (within 7 days) or finish (within 30 days)
    after being recommended them. Used as extra positive training signal.
    Misses are deliberately not returned: passive non-engagement is not a
    negative signal (specs/enhanced-recommendations.md, open questions).
    """
    rows = (
        db.query(RecommendationOutcome.game_id)
        .filter(
            RecommendationOutcome.user_id == user_id,
            or_(RecommendationOutcome.played_within_7d.is_(True), RecommendationOutcome.finished_within_30d.is_(True)),
        )
        .all()
    )
    return {game_id for (game_id,) in rows}
