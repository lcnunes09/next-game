"""record when a game first reached 100% achievement/trophy completion

Revision ID: 0066
Revises: 0065
Create Date: 2026-09-21

UserGame.completed_at: the real, evidence-backed date a game first hit
100% achievement completion, derived from the platform's own per-
achievement/trophy unlock timestamps (see services/completion_capture.py) —
never a fabricated "today" date. Nullable and never backfilled by this
migration; a separate one-time backfill (services/completion_capture.py's
backfill_completion_dates) resolves the existing already-100% population.

UserGameAchievement.trophy_type: PSN-only (bronze/silver/gold/platinum),
mirroring trophy_group_id's own PSN-only precedent — lets completion
capture prefer the actual Platinum trophy's own earned date over a
latest-of-everything approximation.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0066"
down_revision: Union[str, None] = "0065"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_games",
        sa.Column("completed_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "user_game_achievements",
        sa.Column("trophy_type", sa.String(length=20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_game_achievements", "trophy_type")
    op.drop_column("user_games", "completed_at")
