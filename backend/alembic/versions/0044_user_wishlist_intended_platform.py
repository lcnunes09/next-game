"""let a user record which platform they intend to play a wishlisted game on

Revision ID: 0044
Revises: 0043
Create Date: 2026-08-27

A wishlist entry only ever recorded *that* a game was wanted, not on which
platform — no help when the same game is owned across more than one of the
user's platforms (Steam, PS5, ...) and they've already decided which one
they'll actually play it on once they get it. Nullable, no backfill: null
*is* "not decided yet," not a placeholder value to migrate away from.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0044"
down_revision: Union[str, None] = "0043"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_wishlist",
        sa.Column("intended_platform", sa.String(20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_wishlist", "intended_platform")
