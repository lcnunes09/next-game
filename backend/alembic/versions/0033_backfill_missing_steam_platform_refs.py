"""backfill game_platform_refs rows steam sync silently skipped

Revision ID: 0033
Revises: 0032
Create Date: 2026-08-24

0027 backfilled game_platform_refs for every Steam game that existed at the
time, but api/steam.py's own upsert_game never learned to write one for a
game created afterwards — Xbox and PSN sync both do this on creation, Steam
did not. Every Steam game synced since 0027 has a steam_appid but no matching
ref, which is exactly the gap game_merge.py's _platform_ids() has a comment
explaining it has to read UserGameSource to work around.

This is a straight re-run of 0027's Steam backfill INSERT, restricted to games
that still don't have a ref — safe to run even if some already do.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: Union[str, None] = "0032"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STEAM = "steam"


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            INSERT INTO game_platform_refs (game_id, platform, platform_game_id)
            SELECT g.id, :platform, CAST(g.steam_appid AS VARCHAR)
            FROM games g
            WHERE g.steam_appid IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM game_platform_refs r
                  WHERE r.platform = :platform
                    AND r.platform_game_id = CAST(g.steam_appid AS VARCHAR)
              )
            """
        ),
        {"platform": STEAM},
    )


def downgrade() -> None:
    # No-op: this migration only fills a gap left by a bug that has since
    # been fixed at the source (api/steam.py now writes the ref itself), so
    # there is nothing distinguishable to remove — some of these rows may be
    # identical to ones 0027 already created, and rows created since upgrade
    # by the fixed code path are indistinguishable from the backfilled ones.
    pass
