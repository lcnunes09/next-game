"""add ranker_eval_runs table

Revision ID: 0052
Revises: 0051
Create Date: 2026-09-01

Phase 4 of the recommender overhaul: the just-merged learned-ranker eval
gate (_passes_eval_gate) decides whether to save a freshly trained model,
but its decision was only ever logged, never persisted. RANKER_MODEL_PATH
is a single fixed path overwritten in place, so a rejected candidate
leaves no trace at all, and even an accepted model has no earlier
generation on disk to compare a LATER swap against. This table is that
history — one row per retrain attempt, whatever the outcome — so a
regression check can compare against the previous real run's own
recorded metrics, not just a trivial baseline.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0052"
down_revision: Union[str, None] = "0051"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ranker_eval_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("n_samples", sa.Integer(), nullable=True),
        sa.Column("n_train", sa.Integer(), nullable=True),
        sa.Column("n_test", sa.Integer(), nullable=True),
        sa.Column("candidate_ndcg_10", sa.Float(), nullable=True),
        sa.Column("baseline_ndcg_10", sa.Float(), nullable=True),
        sa.Column("previous_ndcg_10", sa.Float(), nullable=True),
        sa.Column("candidate_mrr", sa.Float(), nullable=True),
        sa.Column("trigger", sa.String(length=20), nullable=False, server_default="unknown"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ranker_eval_runs_user_id", "ranker_eval_runs", ["user_id"], unique=False)
    op.create_index("ix_ranker_eval_runs_created_at", "ranker_eval_runs", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_ranker_eval_runs_created_at", table_name="ranker_eval_runs")
    op.drop_index("ix_ranker_eval_runs_user_id", table_name="ranker_eval_runs")
    op.drop_table("ranker_eval_runs")
