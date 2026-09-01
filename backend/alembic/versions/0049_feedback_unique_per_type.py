"""allow like/dislike and dismiss to coexist on the same game

Revision ID: 0049
Revises: 0048
Create Date: 2026-09-01

RecommendationFeedback was unique on (user_id, game_id) alone, so liking
a game and later dismissing it (e.g. a duplicate/wrong-edition listing)
silently overwrote feedback_type from "like" to "dismiss" on the same
row — erasing the taste signal. Dismiss ("don't show me this again") and
like/dislike (a taste signal) are different axes and should be able to
coexist. Widen the unique constraint to (user_id, game_id, feedback_type)
so give_feedback's upsert can look up per feedback type instead of per
game.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0049"
down_revision: Union[str, None] = "0048"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("uq_user_game_rec_feedback", "recommendation_feedback", type_="unique")
    op.create_unique_constraint(
        "uq_user_game_type_rec_feedback",
        "recommendation_feedback",
        ["user_id", "game_id", "feedback_type"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_user_game_type_rec_feedback", "recommendation_feedback", type_="unique")
    op.create_unique_constraint(
        "uq_user_game_rec_feedback",
        "recommendation_feedback",
        ["user_id", "game_id"],
    )
