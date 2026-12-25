"""add failed-lookup state to games

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-25

Records, per game and per lookup (IGDB, HowLongToBeat), how many times the
lookup raised an error, when the next try is allowed and the class of the last
error, so a lookup that keeps failing backs off and finally gives up instead of
being retried every hour for ever. Additive: three counters/timestamps and an
error-class column for each lookup; the downgrade drops only those columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0076"
down_revision: Union[str, None] = "0075"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = ("igdb_attempts", "hltb_attempts", "igdb_next_attempt_at", "hltb_next_attempt_at",
            "igdb_last_error", "hltb_last_error")


def upgrade() -> None:
    for source in ("igdb", "hltb"):
        op.add_column("games", sa.Column(f"{source}_attempts", sa.Integer(), nullable=False, server_default="0"))
        op.add_column("games", sa.Column(f"{source}_next_attempt_at", sa.DateTime(), nullable=True))
        op.add_column("games", sa.Column(f"{source}_last_error", sa.String(100), nullable=True))


def downgrade() -> None:
    for column in _COLUMNS:
        op.drop_column("games", column)
