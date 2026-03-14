"""add_games_name_search_index

Revision ID: 0010
Revises: 0009
Create Date: 2026-03-14 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add index on LOWER(name) for case-insensitive search performance
    op.execute('CREATE INDEX idx_games_name_lower ON games (LOWER(name))')


def downgrade() -> None:
    op.execute('DROP INDEX IF EXISTS idx_games_name_lower')
