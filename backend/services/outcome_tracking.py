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
#: A curve fitted with chat rows included is a different curve, so it has its
#: own name and a reader of the latest row of either name never mixes them.
CALIBRATION_METRIC_WITH_CHAT = "strength_calibration_played_7d_with_chat"
#: Same value as services.chat_pick_tracking.CHAT_DELIVERY_CONTEXT.
CHAT_CONTEXT = "chat"


def _calibration_pairs(db: Session, user_id: int, chat: Optional[bool]) -> list[tuple[float, bool]]:
    """(strength, played within 7 days) for decided outcomes with a stored
    strength. `chat` True keeps chat deliveries only, False everything but
    them, None all of them."""
    query = (
        db.query(RecommendationDelivered.strength_score, RecommendationOutcome.played_within_7d)
        .join(RecommendationOutcome, RecommendationOutcome.delivered_id == RecommendationDelivered.id)
        .filter(
            RecommendationOutcome.user_id == user_id,
            RecommendationDelivered.strength_score.isnot(None),
            RecommendationOutcome.played_within_7d.isnot(None),
        )
    )
    is_chat = RecommendationDelivered.context == CHAT_CONTEXT
    if chat is True:
        query = query.filter(is_chat)
    elif chat is False:
        query = query.filter(or_(RecommendationDelivered.context.is_(None), ~is_chat))
    return [(float(strength), bool(played)) for strength, played in query.all()]


def _group_report(samples: list[tuple[float, bool]]) -> dict:
    from recommender.calibration import expected_calibration_error

    return {
        "sample_count": len(samples),
        "hit_rate": (sum(1 for _, played in samples if played) / len(samples)) if samples else None,
        "raw_ece": expected_calibration_error([(s / 100.0, o) for s, o in samples]) if samples else None,
    }


def calibrate(db: Session, user_id: int, min_samples: Optional[int] = None, include_chat: bool = False) -> dict:
    """
    Fit strength -> played-within-7-days calibration from stored outcomes and
    save it (with its error) as a new ModelPerformance row. Rows without a
    stored strength, or with an open window, are ignored.

    Chat picks are left out of the fit unless `include_chat` is set: many are
    gift ideas, which "played within 7 days" would count as misses. The result
    always carries a `breakdown` of Discover, chat and all rows together (hit
    rate and raw error each) so the choice can be judged on real numbers
    (specs/grounded-chat-picks.md, "Calibration and chat picks").
    """
    from recommender.calibration import DEFAULT_MIN_SAMPLES, expected_calibration_error, fit_calibration

    min_samples = DEFAULT_MIN_SAMPLES if min_samples is None else min_samples
    discover = _calibration_pairs(db, user_id, chat=False)
    chat = _calibration_pairs(db, user_id, chat=True)
    everything = discover + chat
    breakdown = {"discover": _group_report(discover), "chat": _group_report(chat), "all": _group_report(everything)}
    samples = everything if include_chat else discover
    curve = fit_calibration(samples, min_samples=min_samples)
    if curve is None:
        return {"status": "insufficient_data", "sample_count": len(samples), "min_samples": min_samples,
                "included_chat": include_chat, "breakdown": breakdown}

    # Error of the raw score read as a probability vs. the fitted curve's reading.
    raw_ece = expected_calibration_error([(s / 100.0, o) for s, o in samples])
    calibrated_ece = expected_calibration_error([(curve.predict(s), o) for s, o in samples])
    db.add(ModelPerformance(
        user_id=user_id,
        metric_name=CALIBRATION_METRIC_WITH_CHAT if include_chat else CALIBRATION_METRIC,
        sample_count=len(samples),
        ece=calibrated_ece,
        calibration_curve=curve.to_json(),
    ))
    db.commit()
    return {
        "status": "fitted",
        "sample_count": len(samples),
        "included_chat": include_chat,
        "raw_ece": raw_ece,
        "calibrated_ece": calibrated_ece,
        "breakdown": breakdown,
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
