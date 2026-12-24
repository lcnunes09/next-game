"""add switch_play_days

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-24

One row per user, Switch game and day played, with no minutes, so the year
wrap-up calendar and streaks can include Switch (specs/playtime-snapshots.md,
Phase 3). Additive: a new table only, and the downgrade drops just this table.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0073"
down_revision: Union[str, None] = "0072"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "switch_play_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("play_date", sa.Date(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "game_id", "play_date", name="uq_switch_play_day"),
    )
    op.create_index("ix_switch_play_days_user_date", "switch_play_days", ["user_id", "play_date"])
    op.create_index("ix_switch_play_days_id", "switch_play_days", ["id"])


def downgrade() -> None:
    op.drop_index("ix_switch_play_days_id", table_name="switch_play_days")
    op.drop_index("ix_switch_play_days_user_date", table_name="switch_play_days")
    op.drop_table("switch_play_days")
