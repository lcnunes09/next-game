"""add subscription_catalog_entries

Revision ID: 0035
Revises: 0034
Create Date: 2026-08-24

A game's membership in a subscription catalog (Game Pass Console/PC/EA Play,
PlayStation Plus) — a new table rather than a GamePlatformRef row, since
catalog membership is time-varying and a game can hold several sources at
once, neither of which fits GamePlatformRef's static one-row-per-identity
shape. See backend/subscriptions.py and models.SubscriptionCatalogEntry.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: Union[str, None] = "0034"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "subscription_catalog_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["game_id"], ["games.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("game_id", "source", name="uq_subscription_catalog_entry"),
    )
    op.create_index(
        "ix_subscription_catalog_entries_id", "subscription_catalog_entries", ["id"]
    )
    op.create_index(
        "ix_subscription_catalog_entries_source", "subscription_catalog_entries", ["source"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_subscription_catalog_entries_source", table_name="subscription_catalog_entries"
    )
    op.drop_index(
        "ix_subscription_catalog_entries_id", table_name="subscription_catalog_entries"
    )
    op.drop_table("subscription_catalog_entries")
