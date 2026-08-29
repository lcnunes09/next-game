"""drop the legacy user_game_feedback table

Revision ID: 0045
Revises: 0044
Create Date: 2026-08-29

user_game_feedback (thumbs_up/thumbs_down/dismiss/save, one row per user per
game) predates RecommendationFeedback (like/dislike/dismiss, tied to a
specific delivered recommendation, with soft-delete/undo) by about four
weeks and was superseded by it — nothing in the recommender or the frontend
ever read from this table. Confirmed empty before dropping.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0045"
down_revision: Union[str, None] = "0044"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_user_game_feedback_game_id", table_name="user_game_feedback")
    op.drop_index(op.f("ix_user_game_feedback_id"), table_name="user_game_feedback")
    op.drop_index("ix_user_game_feedback_user_id", table_name="user_game_feedback")
    op.drop_table("user_game_feedback")


def downgrade() -> None:
    op.create_table(
        "user_game_feedback",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("feedback_type", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["game_id"], ["games.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "game_id", name="uq_user_game_feedback"),
    )
    op.create_index("ix_user_game_feedback_user_id", "user_game_feedback", ["user_id"], unique=False)
    op.create_index(op.f("ix_user_game_feedback_id"), "user_game_feedback", ["id"], unique=False)
    op.create_index("ix_user_game_feedback_game_id", "user_game_feedback", ["game_id"], unique=False)
