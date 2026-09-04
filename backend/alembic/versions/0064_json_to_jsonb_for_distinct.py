"""convert JSON columns to JSONB (plain json has no equality operator)

Revision ID: 0064
Revises: 0063
Create Date: 2026-09-04

Real, confirmed-live production bug: plain Postgres `json` has no
equality operator, so any query doing `SELECT DISTINCT` over a full
`Game` row (or `UserGameSource` row) fails outright once a `json`-typed
column is selected — `psycopg2.errors.UndefinedFunction: could not
identify an equality operator for type json`. `jsonb` supports equality
(and is the type Postgres itself recommends over `json` for basically
every real use case), so converting fixes this at the root for every
current and future DISTINCT query, rather than patching each query site.

Confirmed live this had been silently breaking THREE separate hourly
Celery tasks since games.igdb_artwork_candidates (0062) was added:
games_needing_embeddings, games_needing_steam_features, and
games_needing_reviews (tasks/sync_tasks.py) each run a `.distinct()`
query over full Game rows for their library/recommended tiers — every
run has been raising and retrying (then giving up) since 0062 shipped,
not just producing degraded results. Never caught by the test suite,
which runs entirely against SQLite (no such restriction).

user_game_sources.platform_extra is the same JSON type with the same
latent risk — no query currently selects it with DISTINCT, but fixing
it now costs nothing and prevents the identical bug the moment one
does.

No data migration needed: `USING column::jsonb` is a lossless,
in-place cast — jsonb round-trips every value json can hold.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0064"
down_revision: Union[str, None] = "0063"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "games", "igdb_artwork_candidates",
        type_=postgresql.JSONB(),
        postgresql_using="igdb_artwork_candidates::jsonb",
    )
    op.alter_column(
        "user_game_sources", "platform_extra",
        type_=postgresql.JSONB(),
        postgresql_using="platform_extra::jsonb",
    )


def downgrade() -> None:
    op.alter_column(
        "user_game_sources", "platform_extra",
        type_=sa.JSON(),
        postgresql_using="platform_extra::json",
    )
    op.alter_column(
        "games", "igdb_artwork_candidates",
        type_=sa.JSON(),
        postgresql_using="igdb_artwork_candidates::json",
    )
