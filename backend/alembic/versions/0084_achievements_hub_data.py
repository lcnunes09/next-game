"""add achievements hub columns to user_game_achievements and platform_accounts

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-31

Adds Phase 1 storage for specs/achievements-hub.md:
- user_game_achievements: rarity_pct, points, is_rare, is_base_game, set_id,
  set_name, icon_url (all nullable so existing rows remain valid) and an
  index on unlocked_at for latest-unlock hub queries.
- platform_accounts: nullable trophy_level (PSN account level).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0084"
down_revision: Union[str, None] = "0083"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("user_game_achievements", sa.Column("rarity_pct", sa.Float(), nullable=True))
    op.add_column("user_game_achievements", sa.Column("points", sa.Integer(), nullable=True))
    op.add_column("user_game_achievements", sa.Column("is_rare", sa.Boolean(), nullable=True))
    op.add_column("user_game_achievements", sa.Column("is_base_game", sa.Boolean(), nullable=True))
    op.add_column("user_game_achievements", sa.Column("set_id", sa.String(length=64), nullable=True))
    op.add_column("user_game_achievements", sa.Column("set_name", sa.String(length=200), nullable=True))
    op.add_column("user_game_achievements", sa.Column("icon_url", sa.String(length=500), nullable=True))
    op.create_index(
        "ix_user_game_achievements_unlocked_at",
        "user_game_achievements",
        ["unlocked_at"],
    )
    op.add_column("platform_accounts", sa.Column("trophy_level", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("platform_accounts") as batch:
        batch.drop_column("trophy_level")
    op.drop_index("ix_user_game_achievements_unlocked_at", table_name="user_game_achievements")
    with op.batch_alter_table("user_game_achievements") as batch:
        batch.drop_column("icon_url")
        batch.drop_column("set_name")
        batch.drop_column("set_id")
        batch.drop_column("is_base_game")
        batch.drop_column("is_rare")
        batch.drop_column("points")
        batch.drop_column("rarity_pct")
