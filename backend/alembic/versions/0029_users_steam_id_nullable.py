"""users.steam_id becomes optional

Revision ID: 0029
Revises: 0028
Create Date: 2026-08-23

Identity moved to platform_accounts, and the API no longer keys anything on a
Steam id. Someone who links only Xbox has no Steam id at all, so requiring one
on the users row would make that account impossible to create.

The column stays for now — Steam-specific code (achievements, reviews, store
lookups) reads it — but it is no longer the identity, and it is no longer
required. The unique index is kept so two users cannot claim the same profile;
in PostgreSQL a unique index permits multiple NULLs, which is what we want.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: Union[str, None] = "0028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("users", "steam_id", existing_type=sa.String(20), nullable=True)


def downgrade() -> None:
    # A user with no Steam id cannot satisfy the old NOT NULL. Fail loudly
    # rather than inventing an id or deleting the account.
    orphaned = op.get_bind().execute(
        sa.text("SELECT count(*) FROM users WHERE steam_id IS NULL")
    ).scalar()
    if orphaned:
        raise RuntimeError(
            f"{orphaned} user(s) have no steam_id (linked via another platform). "
            "Downgrading would require deleting them."
        )
    op.alter_column("users", "steam_id", existing_type=sa.String(20), nullable=False)
