"""add activity window and opt-in auto-pause columns to user_profile

Revision ID: 0081
Revises: 0080
Create Date: 2026-12-29

Adds four user-level preferences backing specs/active-status.md:
- auto_pause_enabled (default false — opt-in for new installs/forks)
- auto_pause_months (default 2)
- auto_pause_require_other_game (default true)
- active_window_days (default 7)

Additive only; existing rows receive safe defaults and downgrade drops just
these four columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0081"
down_revision: Union[str, None] = "0080"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_profile",
        sa.Column("auto_pause_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "user_profile",
        sa.Column("auto_pause_months", sa.Integer(), nullable=False, server_default="2"),
    )
    op.add_column(
        "user_profile",
        sa.Column("auto_pause_require_other_game", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "user_profile",
        sa.Column("active_window_days", sa.Integer(), nullable=False, server_default="7"),
    )


def downgrade() -> None:
    with op.batch_alter_table("user_profile") as batch:
        batch.drop_column("active_window_days")
        batch.drop_column("auto_pause_require_other_game")
        batch.drop_column("auto_pause_months")
        batch.drop_column("auto_pause_enabled")
