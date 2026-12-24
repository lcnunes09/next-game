"""Chat picks join the learning loop Discover already has
(specs/grounded-chat-picks.md, section 6).

Two things are written here, both best effort:

* a delivery row for each new pick the chat lists, so the outcome tracking
  (played within 7 days, finished within 30), calibration and retraining
  (specs/enhanced-recommendations.md) see chat picks like any other;
* a "dismiss" for a pick the player says they already own or do not want,
  the same feedback the Discover card's dismiss button stores.

Neither may break the answer: a failure is logged and the list is still shown.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from models import Game, RecommendationDelivered, RecommendationFeedback, User

logger = logging.getLogger(__name__)

#: Own context, so chat rows never count in Discover's repeat-delivery rotation
#: (recommender.hybrid._repeat_delivery_penalties reads only NULL-context rows).
CHAT_DELIVERY_CONTEXT = "chat"
#: The same version labels the Discover endpoint writes today.
MODEL_VERSION = "tfidf_v1"
RANKING_CONFIG_VERSION = "baseline_v1"


def record_chat_deliveries(db: Session, user: User, games: list[Game], first_rank: int = 1,
                           strengths: Optional[dict] = None) -> dict[int, int]:
    """One delivery per game, ranked in list order from `first_rank`.
    Returns game id -> delivery id; an empty dict if nothing could be saved."""
    if not games:
        return {}
    batch_id = str(uuid.uuid4())
    rows = []
    for offset, game in enumerate(games):
        row = RecommendationDelivered(
            user_id=user.id,
            game_id=game.id,
            rank_position=first_rank + offset,
            recommendation_batch_id=batch_id,
            strength_score=(strengths or {}).get(game.id),
            model_version=MODEL_VERSION,
            ranking_config_version=RANKING_CONFIG_VERSION,
            context=CHAT_DELIVERY_CONTEXT,
        )
        db.add(row)
        rows.append(row)
    try:
        db.commit()
        return {row.game_id: row.id for row in rows}
    except Exception:  # noqa: BLE001 - tracking must not break the chat answer
        logger.warning("[llm] chat_pick_tracking delivery_failed", exc_info=True)
        db.rollback()
        return {}


def record_pick_feedback(db: Session, user: User, names: Iterable[str]) -> int:
    """Store "dismiss" for each named catalog game. Saying it twice keeps one
    row, and a dismissal the player had undone is switched back on. Returns how
    many games now carry an active dismissal from this call."""
    names = list(names)
    if not names:
        return 0
    try:
        games = db.query(Game).filter(Game.name.in_(names)).all()
        stored = 0
        for game in games:
            row = (db.query(RecommendationFeedback)
                   .filter(RecommendationFeedback.user_id == user.id,
                           RecommendationFeedback.game_id == game.id,
                           RecommendationFeedback.feedback_type == "dismiss")
                   .first())
            if row is None:
                db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="dismiss"))
            elif row.removed_at is not None:
                row.removed_at = None
            else:
                continue
            stored += 1
        db.commit()
    except Exception:  # noqa: BLE001
        logger.warning("[llm] chat_pick_tracking feedback_failed", exc_info=True)
        db.rollback()
        return 0
    if stored:
        _drop_discover_cache(user.id)
    return stored


def _drop_discover_cache(user_id: int) -> None:
    """The cached Discover tab would still show the dismissed game."""
    try:
        from api.recommendations import invalidate_discover_batches
        invalidate_discover_batches(user_id)
    except Exception:  # noqa: BLE001
        logger.warning("[llm] chat_pick_tracking cache_clear_failed", exc_info=True)
