"""add play_changes and play_baselines

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-25

The play-change log: one row per game and platform whose lifetime minutes grew
between two checks after a sync, plus the baseline each game is compared against
(specs/year-wrap-up-truthful-data.md). Additive: two new tables, no existing
table or row is touched, and the downgrade drops just these two tables.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0077"
down_revision: Union[str, None] = "0076"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "play_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("observed_on", sa.Date(), nullable=False),
        sa.Column("minutes_gained", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.DateTime(), nullable=False),
        sa.Column("days_since_check", sa.Integer(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_play_changes_user_observed", "play_changes", ["user_id", "observed_on"])
    op.create_index("ix_play_changes_id", "play_changes", ["id"])
    op.create_table(
        "play_baselines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "game_id", "platform", name="uq_play_baseline"),
    )
    op.create_index("ix_play_baselines_id", "play_baselines", ["id"])


def downgrade() -> None:
    op.drop_index("ix_play_baselines_id", table_name="play_baselines")
    op.drop_table("play_baselines")
    op.drop_index("ix_play_changes_id", table_name="play_changes")
    op.drop_index("ix_play_changes_user_observed", table_name="play_changes")
    op.drop_table("play_changes")
