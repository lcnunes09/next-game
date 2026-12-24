"""add unlock_backfill_state and unlock_backfill_marks

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-24

Progress of the slow background fetch of Steam and PlayStation unlock dates
(specs/playtime-snapshots.md, Phase 4): one state row per user, and one mark
per game copy already dealt with so the fetch can stop and resume. Additive:
two new tables, no existing table or row is touched, and the downgrade drops
just these two.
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
        "unlock_backfill_state",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("anytime", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_note", sa.String(200), nullable=True),
    )
    op.create_table(
        "unlock_backfill_marks",
        sa.Column("user_game_source_id", sa.Integer(),
                  sa.ForeignKey("user_game_sources.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("outcome", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("unlock_backfill_marks")
    op.drop_table("unlock_backfill_state")
