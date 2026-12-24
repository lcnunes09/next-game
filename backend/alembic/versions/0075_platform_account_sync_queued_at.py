"""add platform_accounts.sync_queued_at

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-24

When Sync is pressed the account is marked queued until a worker starts the
run, so the UI can show that the press registered without claiming the run
itself. Additive: one nullable column; the downgrade drops only that column.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0075"
down_revision: Union[str, None] = "0074"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("platform_accounts", sa.Column("sync_queued_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("platform_accounts", "sync_queued_at")
