"""store strength at delivery and add model_performance

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-23

Additive and reversible: a nullable strength_score on recommendation_delivered
(existing rows stay null) and a model_performance history table.
See specs/enhanced-recommendations.md Phase 5.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0068"
down_revision: Union[str, None] = "0067"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("recommendation_delivered", sa.Column("strength_score", sa.Float(), nullable=True))
    op.create_table(
        "model_performance",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("metric_name", sa.String(length=64), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("ece", sa.Float(), nullable=True),
        sa.Column("calibration_curve", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_model_performance_user_metric", "model_performance", ["user_id", "metric_name"])
    op.create_index("ix_model_performance_id", "model_performance", ["id"])


def downgrade() -> None:
    op.drop_index("ix_model_performance_id", table_name="model_performance")
    op.drop_index("ix_model_performance_user_metric", table_name="model_performance")
    op.drop_table("model_performance")
    op.drop_column("recommendation_delivered", "strength_score")
