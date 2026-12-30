"""add merge_history table and users.merge_history_retention_days

Revision ID: 0083
Revises: 0082
Create Date: 2026-12-30

Adds Phase 3 storage for specs/merge-safety-and-undo.md:
- users.merge_history_retention_days (default 90; 0 = never prune)
- merge_history table holding JSON/JSONB snapshots of manual merges
  with plain integer winner_game_id / loser_game_id so history survives
  deletion or later merges of either Game row.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0083"
down_revision: Union[str, None] = "0082"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_column() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "merge_history_retention_days",
            sa.Integer(),
            nullable=False,
            server_default="90",
        ),
    )
    op.create_table(
        "merge_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("winner_game_id", sa.Integer(), nullable=False),
        sa.Column("loser_game_id", sa.Integer(), nullable=False),
        sa.Column("winner_name", sa.String(length=200), nullable=False),
        sa.Column("loser_name", sa.String(length=200), nullable=False),
        sa.Column("merge_source", sa.String(length=20), nullable=False, server_default="manual"),
        sa.Column("snapshot_json", _json_column(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_merge_history_user_id", "merge_history", ["user_id"])
    op.create_index("ix_merge_history_created_at", "merge_history", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_merge_history_created_at", table_name="merge_history")
    op.drop_index("ix_merge_history_user_id", table_name="merge_history")
    op.drop_table("merge_history")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("merge_history_retention_days")
