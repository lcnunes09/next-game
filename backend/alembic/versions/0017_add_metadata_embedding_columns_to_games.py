"""add metadata embedding columns to games

Revision ID: 7843410de755
Revises: 0016
Create Date: 2026-03-14 19:41:36.365772

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0017'
down_revision: Union[str, None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add metadata embedding columns for semantic similarity
    op.add_column('games', sa.Column('metadata_embedding', sa.LargeBinary(), nullable=True))
    op.add_column('games', sa.Column('metadata_embedding_version', sa.String(length=20), nullable=True))
    op.add_column('games', sa.Column('metadata_embedded_at', sa.DateTime(), nullable=True))
    
    # Add diversity_score to recommendations
    op.add_column('recommendations', sa.Column('diversity_score', sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column('recommendations', 'diversity_score')
    op.drop_column('games', 'metadata_embedded_at')
    op.drop_column('games', 'metadata_embedding_version')
    op.drop_column('games', 'metadata_embedding')
