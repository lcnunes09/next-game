"""add recommendation_outcomes

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-23

One row per delivered recommendation recording whether the game was played
within 7 days and finished within 30 days (null = window still open).
See specs/enhanced-recommendations.md Phase 5.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0067"
down_revision: Union[str, None] = "0066"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "recommendation_outcomes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("delivered_id", sa.Integer(), sa.ForeignKey("recommendation_delivered.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id"), nullable=False),
        sa.Column("played_within_7d", sa.Boolean(), nullable=True),
        sa.Column("finished_within_30d", sa.Boolean(), nullable=True),
        sa.Column("measured_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("delivered_id", name="uq_rec_outcome_delivered"),
    )
    op.create_index("ix_rec_outcome_user_id", "recommendation_outcomes", ["user_id"])
    op.create_index("ix_recommendation_outcomes_id", "recommendation_outcomes", ["id"])


def downgrade() -> None:
    op.drop_index("ix_recommendation_outcomes_id", table_name="recommendation_outcomes")
    op.drop_index("ix_rec_outcome_user_id", table_name="recommendation_outcomes")
    op.drop_table("recommendation_outcomes")
