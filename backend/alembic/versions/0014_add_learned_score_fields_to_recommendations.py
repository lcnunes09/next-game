"""add_learned_score_fields_to_recommendations

Revision ID: 0014
Revises: 0013
Create Date: 2026-03-14 17:51:58.531705

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0014'
down_revision: Union[str, None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('recommendations', sa.Column('learned_score', sa.Float(), nullable=True))
    op.add_column('recommendations', sa.Column('using_learned_ranker', sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column('recommendations', 'using_learned_ranker')
    op.drop_column('recommendations', 'learned_score')
