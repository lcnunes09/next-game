"""add users.time_zone

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-25

The owner's IANA time zone, so the year wrap-up cuts play days at local
midnight instead of UTC midnight (specs/year-wrap-up-truthful-data.md).
Additive: one column, filled with 'UTC' for every existing row, which is what
the wrap-up used before the setting. The downgrade drops just this column.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0078"
down_revision: Union[str, None] = "0077"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("time_zone", sa.String(64), nullable=False, server_default="UTC"),
    )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("time_zone")
