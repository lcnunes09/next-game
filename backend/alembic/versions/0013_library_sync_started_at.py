"""replace library_sync_in_progress with library_sync_started_at

Revision ID: 0013
Revises: 0012
Create Date: 2026-03-30

Boolean cannot encode staleness; nullable timestamp enables recovery when a
worker dies mid-sync (see STALE_SYNC_MAX_AGE in api.library).
"""
from alembic import op
import sqlalchemy as sa


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("library_sync_started_at", sa.DateTime(), nullable=True),
    )
    op.drop_column("users", "library_sync_in_progress")


def downgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "library_sync_in_progress",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.drop_column("users", "library_sync_started_at")
