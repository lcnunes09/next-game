"""drop users.steam_id — identity lives on platform_accounts

Revision ID: 0030
Revises: 0029
Create Date: 2026-08-24

The last Steam-shaped thing in the schema. Identity moved to platform_accounts
in 0027, the API stopped keying on a Steam id in 0029, and nothing in the
application reads this column any more: a user's Steam id is the
platform_user_id of their linked Steam account.

Keeping it would mean the same identity in two places, and the copy nothing
reads is the one that drifts — the same argument that retired
users.library_sync_* in 0028.

The downgrade restores the column and repopulates it from the Steam accounts.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: Union[str, None] = "0029"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STEAM = "steam"


def upgrade() -> None:
    # Refuse to drop an id that was never copied onto an account.
    conn = op.get_bind()
    orphaned = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM users u
            WHERE u.steam_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM platform_accounts a
                  WHERE a.user_id = u.id
                    AND a.platform = :platform
                    AND a.platform_user_id = u.steam_id
              )
            """
        ),
        {"platform": STEAM},
    ).scalar()
    if orphaned:
        raise RuntimeError(
            f"{orphaned} user(s) have a steam_id with no matching Steam "
            "platform_account. Run 0027 first — dropping this column now would "
            "lose their Steam identity."
        )

    op.drop_index("ix_users_steam_id", table_name="users")
    op.drop_column("users", "steam_id")


def downgrade() -> None:
    op.add_column("users", sa.Column("steam_id", sa.String(20), nullable=True))
    op.get_bind().execute(
        sa.text(
            """
            UPDATE users u
            SET steam_id = a.platform_user_id
            FROM platform_accounts a
            WHERE a.user_id = u.id AND a.platform = :platform
            """
        ),
        {"platform": STEAM},
    )
    op.create_index("ix_users_steam_id", "users", ["steam_id"], unique=True)
