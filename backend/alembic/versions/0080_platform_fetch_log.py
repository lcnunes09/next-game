"""add platform_fetch_log, the record of what each platform sync last read

Revision ID: 0080
Revises: 0079
Create Date: 2026-12-26

A capped sync reads only part of a large library per run. This table keeps, per
user, service and item, when it was last read, so the next run starts with items
never read and then the oldest. It only adds a table; nothing existing changes
and the downgrade drops just that table.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0080"
down_revision: Union[str, None] = "0079"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "platform_fetch_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service", sa.String(20), nullable=False),
        sa.Column("item_key", sa.String(64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "service", "item_key", name="uq_platform_fetch_log_item"),
    )


def downgrade() -> None:
    op.drop_table("platform_fetch_log")
