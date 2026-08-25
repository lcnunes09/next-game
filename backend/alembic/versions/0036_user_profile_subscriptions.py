"""add subscription preference fields to user_profile

Revision ID: 0036
Revises: 0035
Create Date: 2026-08-24

Lets a user declare "I have Xbox Game Pass" (with tier) and/or "I have
PlayStation Plus" so the recommender can factor subscription-catalog games
in. gamepass_tier is needed because Game Pass's catalog is generic per tier,
not account-specific; PS Plus needs no equivalent tier field since its
catalog (see services/ps_plus_sync.py, a later phase) already reflects
whatever the linked account's own subscription actually grants.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: Union[str, None] = "0035"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_profile",
        sa.Column("has_gamepass", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("user_profile", sa.Column("gamepass_tier", sa.String(10), nullable=True))
    op.add_column(
        "user_profile",
        sa.Column("has_ps_plus", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("user_profile", "has_ps_plus")
    op.drop_column("user_profile", "gamepass_tier")
    op.drop_column("user_profile", "has_gamepass")
