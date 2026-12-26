"""clear review-exhausted marks left by failed Steam calls

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-26

Steam retired the old reviews endpoint, and the app then read every failed call
as "this game has no reviews" and set games.reviews_exhausted_at, so those games
were never retried. This clears that mark for games that have no saved reviews,
so the next enrichment pass asks Steam again. Games that really have none are
simply marked again after one clean empty reply.

No rows are deleted and no review data changes: reviews_exhausted_at is only a
"don't ask again" hint. It cannot be restored per game, so the downgrade is a
no-op (the old marks were wrong anyway). Back up first with `next-game backup`.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0079"
down_revision: Union[str, None] = "0078"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE games
        SET reviews_exhausted_at = NULL
        WHERE reviews_exhausted_at IS NOT NULL
          AND (steam_appid IS NULL
               OR NOT EXISTS (SELECT 1 FROM game_reviews r WHERE r.steam_appid = games.steam_appid))
        """
    )


def downgrade() -> None:
    # Nothing to undo: the cleared marks were set by failed calls.
    pass
