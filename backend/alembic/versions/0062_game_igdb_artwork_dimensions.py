"""add igdb_artwork_width/height/candidates to games

Revision ID: 0062
Revises: 0061
Create Date: 2026-09-03

Part of a live, user-reported hero-image investigation: igdb_artwork_url
was picked as "the first landscape entry" from IGDB's artworks array,
with width/height fetched but discarded after that check — no
resolution floor, no persisted dimensions, no fallback pool. A low
native-resolution pick renders blurry once stretched to fill a card, and
when the hourly validator (services/image_validation.py) later flags a
pick as corrupted/badly-composed, there's no real alternative to promote
— it nulls out to header_image/placeholder instead.

igdb_artwork_width/height persist the chosen candidate's real pixel
size (so a low-resolution pick can be identified without re-fetching the
image). igdb_artwork_candidates holds the runner-up landscape candidates
that cleared the new resolution floor, letting the validator promote a
real next option on failure. Not backfilled onto existing rows — these
populate going forward, on the next enrichment/ingest pass, same
precedent as igdb_version_parent/igdb_status.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0062"
down_revision: Union[str, None] = "0061"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("games", sa.Column("igdb_artwork_width", sa.Integer(), nullable=True))
    op.add_column("games", sa.Column("igdb_artwork_height", sa.Integer(), nullable=True))
    op.add_column("games", sa.Column("igdb_artwork_candidates", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "igdb_artwork_candidates")
    op.drop_column("games", "igdb_artwork_height")
    op.drop_column("games", "igdb_artwork_width")
