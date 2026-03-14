"""add_category_to_filter_dlc

Revision ID: 0009
Revises: 0008
Create Date: 2026-03-14 00:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add category column to games table (0=main_game, 1=dlc_addon, 2=expansion, etc.)
    # NULL means unknown/not yet enriched
    op.add_column('games', sa.Column('category', sa.Integer(), nullable=True))
    
    # Add age_ratings array to store ESRB/PEGI ratings
    # We'll use this to filter adult content (ESRB: AO = Adults Only, PEGI: 18)
    op.add_column('games', sa.Column('age_ratings', sa.ARRAY(sa.Integer()), nullable=True))


def downgrade() -> None:
    op.drop_column('games', 'age_ratings')
    op.drop_column('games', 'category')
