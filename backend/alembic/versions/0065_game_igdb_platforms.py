"""track which platforms IGDB lists a game as released on

Revision ID: 0065
Revises: 0064
Create Date: 2026-09-06

Answers "where can I get this" (surfaced on Catalog/Discover/Wishlist cards
and the detail modal) and "is this a platform exclusive" — a different
question from the existing UserGame.platforms property, which only ever
covers a platform this specific user already owns the game on. IGDB's own
`platforms` field was already being requested in one unused query
(_fetch_master_batch) and silently dropped; every other ingest/enrichment
path never requested it at all. Nullable, no backfill via this migration —
see services/igdb_catalog.backfill_platforms for the live one-time catch-up
this PR also ships.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0065"
down_revision: Union[str, None] = "0064"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("igdb_platforms", sa.ARRAY(sa.String()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "igdb_platforms")
