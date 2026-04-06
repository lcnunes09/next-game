"""add_igdb_slug_to_games

Revision ID: 46a5416dd43a
Revises: 0010
Create Date: 2026-03-28 00:00:00.000000

Restores the revision graph when the DB was migrated from another checkout
that applied this migration but the file was missing locally. upgrade() is
idempotent so re-running is safe if the column already exists.
"""
from alembic import op
import sqlalchemy as sa


revision = "46a5416dd43a"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    cols = [c["name"] for c in insp.get_columns("games")]
    if "igdb_slug" not in cols:
        op.add_column("games", sa.Column("igdb_slug", sa.String(200), nullable=True))


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    cols = [c["name"] for c in insp.get_columns("games")]
    if "igdb_slug" in cols:
        op.drop_column("games", "igdb_slug")
