"""drop the Steam-shaped sync state from users

Revision ID: 0028
Revises: 0027
Create Date: 2026-08-23

0027 copied sync state onto platform_accounts; the application now reads and
writes it there. These three columns are the old copy, and keeping them would
mean the same fact living in two places — the one nothing reads would go stale
on the next sync.

They could only ever describe one sync, which is the reason they had to move: a
failing Xbox sync would otherwise mark the Steam library broken, and
"last synced" would not say which platform.

The downgrade restores the columns and copies the Steam account's state back, so
this is reversible without data loss.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: Union[str, None] = "0027"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STEAM = "steam"


def upgrade() -> None:
    # Guard against dropping state that was never copied across — if 0027's
    # backfill did not run, this would destroy the only copy.
    conn = op.get_bind()
    orphaned = conn.execute(
        sa.text(
            """
            SELECT count(*) FROM users u
            WHERE u.steam_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM platform_accounts a
                  WHERE a.user_id = u.id AND a.platform = :platform
              )
            """
        ),
        {"platform": STEAM},
    ).scalar()
    if orphaned:
        raise RuntimeError(
            f"{orphaned} user(s) have no Steam platform_account. "
            "Run 0027 first — dropping these columns now would lose their sync state."
        )

    op.drop_column("users", "library_sync_started_at")
    op.drop_column("users", "library_sync_last_error")
    op.drop_column("users", "last_sync_at")


def downgrade() -> None:
    op.add_column("users", sa.Column("last_sync_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("library_sync_last_error", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("library_sync_started_at", sa.DateTime(), nullable=True))

    op.get_bind().execute(
        sa.text(
            """
            UPDATE users u
            SET last_sync_at = a.last_sync_at,
                library_sync_started_at = a.sync_started_at,
                library_sync_last_error = a.sync_last_error
            FROM platform_accounts a
            WHERE a.user_id = u.id AND a.platform = :platform
            """
        ),
        {"platform": STEAM},
    )
