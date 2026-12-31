"""add orthogonal trophy hunt columns to user_games

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-31

Adds Phase 1 storage for specs/trophy-hunt.md:
- user_games.trophy_hunting: boolean NOT NULL default false
- user_games.trophy_hunt_goal: nullable varchar(16) ('base' | 'full' | NULL)
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0085"
down_revision: Union[str, None] = "0084"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_games",
        sa.Column(
            "trophy_hunting",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "user_games",
        sa.Column("trophy_hunt_goal", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("user_games") as batch:
        batch.drop_column("trophy_hunt_goal")
        batch.drop_column("trophy_hunting")
