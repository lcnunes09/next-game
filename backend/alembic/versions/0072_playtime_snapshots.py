"""add playtime_snapshots

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-24

One row per user, game, platform and week holding that platform's lifetime
playtime, so hours per month and per year can be worked out later
(specs/playtime-snapshots.md). Additive: a new table only, no existing table
or row is touched, and the downgrade drops just this table.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0072"
down_revision: Union[str, None] = "0071"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "playtime_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("playtime_minutes", sa.Integer(), nullable=True),
        sa.Column("playtime_2weeks", sa.Integer(), nullable=True),
        sa.Column("last_played", sa.DateTime(), nullable=True),
        sa.Column("synced_at", sa.DateTime(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "game_id", "platform", "week_start", name="uq_playtime_snapshot_week"),
    )
    op.create_index("ix_playtime_snapshots_user_week", "playtime_snapshots", ["user_id", "week_start"])
    op.create_index("ix_playtime_snapshots_id", "playtime_snapshots", ["id"])


def downgrade() -> None:
    op.drop_index("ix_playtime_snapshots_id", table_name="playtime_snapshots")
    op.drop_index("ix_playtime_snapshots_user_week", table_name="playtime_snapshots")
    op.drop_table("playtime_snapshots")
