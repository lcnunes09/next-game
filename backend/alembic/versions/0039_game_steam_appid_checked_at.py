"""track when a game's Steam appid lookup was last attempted

Revision ID: 0039
Revises: 0038
Create Date: 2026-08-25

The on-demand catalog enrichment endpoint backfills a game's Steam appid
via IGDB's external_games mapping when it's missing. Every other
enrichment step it runs (IGDB genres/themes, HLTB times, community tags)
stamps its own "attempted" marker unconditionally, win or lose, so it never
retries a game that genuinely has no match. The appid backfill had no such
marker — a game IGDB has no Steam listing for stays permanently unmatched,
so the step just kept re-running forever. Confirmed in production: a
client-side bug caused one game to be opened repeatedly, and this step
alone made 2,000+ real IGDB requests for a lookup that could never succeed.

Nullable and left unbackfilled: existing rows' history of whether/when this
was tried is not recoverable, and a null value just means "try once," the
same as any newly-ingested row.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: Union[str, None] = "0038"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("steam_appid_checked_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "steam_appid_checked_at")
