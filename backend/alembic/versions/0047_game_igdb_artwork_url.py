"""add a game's IGDB widescreen artwork url, for a universal hero image

Revision ID: 0047
Revises: 0046
Create Date: 2026-08-30

The game detail modal's hero image reuses header_image for every platform,
but that field holds a different shape per source: Steam's is a real wide
banner, Xbox/PlayStation sync write a tile/icon into it, and IGDB's own
cover fallback is portrait box art — none but Steam's is banner-shaped, so
non-Steam titles get heavily cropped by the fixed-height hero. IGDB's
`artworks` field is landscape (~16:9) and the one genuinely universal wide
image across all three platforms once a game is IGDB-matched. Nullable, no
backfill here — see the follow-up backfill script for already-enriched
games; new/re-enriched games pick it up going forward.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0047"
down_revision: Union[str, None] = "0046"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("igdb_artwork_url", sa.String(length=500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "igdb_artwork_url")
