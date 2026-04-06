"""add user.library_sync_last_error

Revision ID: 0014
Revises: 0013
Create Date: 2026-03-28

Surfaces background Steam sync failures to the client via GET .../sync-status.
"""
from alembic import op
import sqlalchemy as sa


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("library_sync_last_error", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "library_sync_last_error")
