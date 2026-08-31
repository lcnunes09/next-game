"""track when a game's Steam review fetch is exhausted, not just short

Revision ID: 0048
Revises: 0047
Create Date: 2026-08-30

games_needing_reviews() selects games with fewer than
REVIEWS_PER_GAME_TARGET saved reviews — for a small/niche title Steam
genuinely only has a handful of reviews for, that count can never reach
the target, so the game was re-selected by every single enrichment run
forever. Confirmed live: a one-off backfill spun on the same ~21 owned
games (9-24 real reviews each) for hundreds of consecutive attempts
without ever reaching the rest of the library. Nullable, no backfill —
the next enrichment pass over each game sets it once fetch_reviews
returns fewer than the target.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0048"
down_revision: Union[str, None] = "0047"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("reviews_exhausted_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "reviews_exhausted_at")
