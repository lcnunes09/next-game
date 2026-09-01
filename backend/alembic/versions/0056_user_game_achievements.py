"""add user_game_achievements (per-achievement/trophy detail)

Revision ID: 0056
Revises: 0055
Create Date: 2026-09-01

Grounded continue-playing nudges, PR1: every platform's sync already fetches
per-achievement/trophy detail (name, description, unlock state) from its own
API before collapsing it to the aggregate counts on user_game_sources — this
table is where that detail actually gets to survive, so a nudge can cite a
specific locked achievement instead of only a bare percentage.

Keyed off user_game_sources, not user_games directly — detail is inherently
per-platform (a Steam and an Xbox copy of the same game have independently
unlocked achievement lists).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0056"
down_revision: Union[str, None] = "0055"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_game_achievements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_game_source_id", sa.Integer(), nullable=False),
        sa.Column("external_key", sa.String(200), nullable=False),
        sa.Column("name", sa.String(300), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("unlocked", sa.Boolean(), nullable=False),
        sa.Column("unlocked_at", sa.DateTime(), nullable=True),
        sa.Column("trophy_group_id", sa.String(20), nullable=True),
        sa.Column("fetched_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_game_source_id"], ["user_game_sources.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_game_source_id", "external_key", name="uq_user_game_achievement"),
    )
    op.create_index("ix_user_game_achievements_id", "user_game_achievements", ["id"])
    op.create_index("ix_user_game_achievements_source_id", "user_game_achievements", ["user_game_source_id"])


def downgrade() -> None:
    op.drop_index("ix_user_game_achievements_source_id", table_name="user_game_achievements")
    op.drop_index("ix_user_game_achievements_id", table_name="user_game_achievements")
    op.drop_table("user_game_achievements")
