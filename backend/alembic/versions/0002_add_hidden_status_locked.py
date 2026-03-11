"""add hidden and status_locked to user_games

Revision ID: 0002
Revises: 0001
Create Date: 2026-03-11
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_games",
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "user_games",
        sa.Column("status_locked", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("user_games", "status_locked")
    op.drop_column("user_games", "hidden")
