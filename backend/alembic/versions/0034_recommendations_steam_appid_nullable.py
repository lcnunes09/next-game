"""allow recommendations.steam_appid to be null

Revision ID: 0034
Revises: 0033
Create Date: 2026-08-24

recommendations.steam_appid was NOT NULL from when every recommendable game
came from Steam. Once Xbox/PSN games entered the recommendable pool (a game
like an Xbox-only title has no Steam appid at all), every save_recommendations
call that picked one crashed with a NotNullViolation and rolled back the
entire batch — the refresh endpoint kept failing silently and the frontend
kept retrying it forever, never surfacing an error.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: Union[str, None] = "0033"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("recommendations", "steam_appid", nullable=True)


def downgrade() -> None:
    op.alter_column("recommendations", "steam_appid", nullable=False)
