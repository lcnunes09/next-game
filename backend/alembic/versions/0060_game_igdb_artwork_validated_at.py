"""add igdb_artwork_validated_at to games

Revision ID: 0060
Revises: 0059
Create Date: 2026-09-03

Confirmed live: IGDB's own `artworks` field can contain a genuine,
valid-JPEG, 200-OK image that is nonetheless entirely solid black (e.g.
"Chaos Warrior") — no existing signal (HTTP status, content-type,
width/height) catches this, only the actual pixels do
(services/image_validation.py). This column tracks whether/when a
game's igdb_artwork_url has been pixel-checked, so validate_artwork_task
converges over the catalog once instead of re-checking an
already-validated URL on every run.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0060"
down_revision: Union[str, None] = "0059"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("games", sa.Column("igdb_artwork_validated_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "igdb_artwork_validated_at")
