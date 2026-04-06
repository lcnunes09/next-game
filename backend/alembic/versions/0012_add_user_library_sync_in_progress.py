"""add user.library_sync_in_progress

Revision ID: 0012
Revises: 46a5416dd43a
Create Date: 2026-03-30

Allows sync-status polling during re-sync; previously last_sync_at alone
made the API report "complete" while background work was still running.
"""
from alembic import op
import sqlalchemy as sa


revision = "0012"
down_revision = "46a5416dd43a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "library_sync_in_progress",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "library_sync_in_progress")
