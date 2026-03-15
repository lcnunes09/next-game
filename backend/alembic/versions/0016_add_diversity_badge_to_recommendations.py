"""add diversity_badge to recommendations

Revision ID: 0016
Revises: 0015
Create Date: 2026-03-14 18:46:25.853769

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0016'
down_revision: Union[str, None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('recommendations', sa.Column('diversity_badge', sa.String(length=50), nullable=True))


def downgrade() -> None:
    op.drop_column('recommendations', 'diversity_badge')
