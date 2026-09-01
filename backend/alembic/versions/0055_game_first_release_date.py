"""add first_release_date to games

Revision ID: 0055
Revises: 0054
Create Date: 2026-09-01

New-releases lane: the catalog ingest rating-count floor (rating_count
>= 10) structurally excludes brand-new titles, since a game can't
accumulate 10 IGDB ratings before it's had time to be played. This
column carries IGDB's full first_release_date (release_year is a
derived, year-only display scalar truncated from the same source at
ingest time) so a dedicated ingest path can define a "new" window with
real day-level precision. Not backfilled onto the existing ~10k catalog
rows — a game old enough to have cleared the rating-gated path is by
construction no longer "new".
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0055"
down_revision: Union[str, None] = "0054"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("games", sa.Column("first_release_date", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "first_release_date")
