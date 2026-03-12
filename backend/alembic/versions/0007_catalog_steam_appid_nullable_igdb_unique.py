"""Catalog: nullable steam_appid, unique igdb_id for discover games

Revision ID: 0007
Revises: 0006
Create Date: 2026-03-12

Allows games from the discover catalog (IGDB-only, no Steam link).
- steam_appid nullable; unique only when not null.
- igdb_id unique when not null to avoid duplicate catalog entries.
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    # PostgreSQL: make steam_appid nullable, replace unique index with partial unique
    conn = op.get_bind()
    dialect = conn.dialect.name

    if dialect == "postgresql":
        op.alter_column(
            "games",
            "steam_appid",
            existing_type=sa.Integer(),
            nullable=True,
        )
        op.drop_index("ix_games_steam_appid", table_name="games")
        op.create_index(
            "ix_games_steam_appid",
            "games",
            ["steam_appid"],
            unique=True,
            postgresql_where=sa.text("steam_appid IS NOT NULL"),
        )
        op.create_index(
            "ix_games_igdb_id",
            "games",
            ["igdb_id"],
            unique=True,
            postgresql_where=sa.text("igdb_id IS NOT NULL"),
        )
    else:
        # SQLite: tests use Base.metadata.create_all(), not migrations.
        # No-op for SQLite; model change is enough for test schema.
        pass


def downgrade():
    conn = op.get_bind()
    dialect = conn.dialect.name

    if dialect == "postgresql":
        op.drop_index("ix_games_igdb_id", table_name="games")
        op.drop_index("ix_games_steam_appid", table_name="games")
        op.create_index("ix_games_steam_appid", "games", ["steam_appid"], unique=True)
        op.alter_column(
            "games",
            "steam_appid",
            existing_type=sa.Integer(),
            nullable=False,
        )
    else:
        pass
