"""add_ranking_config_table

Revision ID: 0013
Revises: 0012
Create Date: 2026-03-14 17:35:57.543510

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0020'
down_revision: Union[str, None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('ranking_config',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('version', sa.String(length=32), nullable=False),
    sa.Column('content_weight', sa.Float(), nullable=False),
    sa.Column('learned_weight', sa.Float(), nullable=False),
    sa.Column('novelty_weight', sa.Float(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('version')
    )
    op.create_index('ix_ranking_config_created_at', 'ranking_config', ['created_at'], unique=False)
    op.create_index(op.f('ix_ranking_config_id'), 'ranking_config', ['id'], unique=False)
    op.create_index('ix_ranking_config_is_active', 'ranking_config', ['is_active'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_ranking_config_is_active', table_name='ranking_config')
    op.drop_index(op.f('ix_ranking_config_id'), table_name='ranking_config')
    op.drop_index('ix_ranking_config_created_at', table_name='ranking_config')
    op.drop_table('ranking_config')
