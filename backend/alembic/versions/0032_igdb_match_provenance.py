"""record how a game was matched to IGDB

Revision ID: 0032
Revises: 0031
Create Date: 2026-08-24

Steam games are matched by app id, which is exact. Games from anywhere else can
only be matched by name, and a wrong name match is silent: the game acquires
another game's genres and themes, the recommender learns from them, and nothing
errors.

Recording the confidence and the method makes that recoverable. When a
recommendation later looks wrong, you can tell whether the metadata behind it
was looked up or guessed, and the weak matches can be listed for review instead
of being indistinguishable from the exact ones.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: Union[str, None] = "0031"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("games", sa.Column("igdb_match_confidence", sa.Float(), nullable=True))
    op.add_column("games", sa.Column("igdb_match_method", sa.String(20), nullable=True))

    # Both paths that existed before this migration were exact lookups by id,
    # so backfill them as such rather than leaving them indistinguishable from
    # the guessed matches that are about to become possible.
    conn = op.get_bind()

    # Library games: matched through IGDB's Steam app id index.
    conn.execute(
        sa.text(
            """
            UPDATE games
            SET igdb_match_method = 'steam_appid', igdb_match_confidence = 1.0
            WHERE igdb_enriched_at IS NOT NULL AND steam_appid IS NOT NULL
            """
        )
    )

    # Catalog games: pulled from IGDB directly, so the id is the source.
    conn.execute(
        sa.text(
            """
            UPDATE games
            SET igdb_match_method = 'igdb_id', igdb_match_confidence = 1.0
            WHERE igdb_enriched_at IS NOT NULL
              AND steam_appid IS NULL
              AND igdb_id IS NOT NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_column("games", "igdb_match_method")
    op.drop_column("games", "igdb_match_confidence")
