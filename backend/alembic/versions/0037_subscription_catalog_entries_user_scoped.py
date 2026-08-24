"""scope subscription_catalog_entries per-user for account-specific sources

Revision ID: 0037
Revises: 0036
Create Date: 2026-08-24

0035 modeled subscription catalog membership as a purely global fact — true
for Game Pass (same catalog for every subscriber in a market) but wrong for
PlayStation Plus, whose catalog reflects whatever tier the specific linked
account's own npsso grants. Left as-is, two different NextGame users with
different PSN accounts would incorrectly share PS Plus catalog rows.

Adds a nullable user_id: null for global sources (Game Pass), set for
account-scoped ones (PS Plus). The single global unique constraint from 0035
is replaced with two partial ones — one per kind — so a duplicate is still
impossible within each, without forcing every row through the same shape.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: Union[str, None] = "0036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "subscription_catalog_entries",
        sa.Column("user_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_subscription_catalog_entries_user_id",
        "subscription_catalog_entries", "users",
        ["user_id"], ["id"], ondelete="CASCADE",
    )

    op.drop_constraint(
        "uq_subscription_catalog_entry", "subscription_catalog_entries", type_="unique"
    )
    op.create_index(
        "uq_subscription_catalog_entry_global",
        "subscription_catalog_entries", ["game_id", "source"],
        unique=True, postgresql_where=sa.text("user_id IS NULL"),
    )
    op.create_index(
        "uq_subscription_catalog_entry_per_user",
        "subscription_catalog_entries", ["game_id", "source", "user_id"],
        unique=True, postgresql_where=sa.text("user_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_subscription_catalog_entry_per_user", table_name="subscription_catalog_entries")
    op.drop_index("uq_subscription_catalog_entry_global", table_name="subscription_catalog_entries")
    op.create_unique_constraint(
        "uq_subscription_catalog_entry", "subscription_catalog_entries", ["game_id", "source"]
    )
    op.drop_constraint(
        "fk_subscription_catalog_entries_user_id", "subscription_catalog_entries", type_="foreignkey"
    )
    op.drop_column("subscription_catalog_entries", "user_id")
