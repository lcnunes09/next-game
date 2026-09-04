"""add igdb_cover_url to games

Revision ID: 0063
Revises: 0062
Create Date: 2026-09-03

Fixes a real, confirmed-live regression introduced by 0062's sibling PR
(header_image no longer sourced from IGDB's cover art): the portrait
GameCard grid (Library, Catalog — every caller renders it with
usePortraitCover=true, confirmed live, there is no landscape caller) was
ALSO relying on header_image as its portrait-cover fallback for any
non-Steam game, and that usage was actually correct — IGDB's t_cover_big
cover art is portrait, matching GameCard's own aspect-3/4 box. Removing
it from header_image (correctly, for the LANDSCAPE misuse in DiscoverCard/
GameDetailModal) left ~10,146 catalog games with no image at all in the
portrait grid.

igdb_cover_url gives the portrait cover its own, correctly-typed home —
never conflated with the landscape header_image field again. Not
backfilled by this migration itself; a live backfill script populates it
immediately after deploy (existing catalog rows already carry igdb_id,
so this doesn't need to wait for the natural weekly re-ingest cadence).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0063"
down_revision: Union[str, None] = "0062"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("games", sa.Column("igdb_cover_url", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "igdb_cover_url")
