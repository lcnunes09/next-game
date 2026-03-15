"""add_exploration_preference_to_user_profile

Revision ID: 0015
Revises: 0014
Create Date: 2026-03-14 17:56:09.470262

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0015'
down_revision: Union[str, None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add column as nullable first, then set default, then make NOT NULL
    op.add_column('user_profile', sa.Column('exploration_preference', sa.Float(), nullable=True))
    op.execute("UPDATE user_profile SET exploration_preference = 0.5 WHERE exploration_preference IS NULL")
    op.alter_column('user_profile', 'exploration_preference', nullable=False, server_default='0.5')


def downgrade() -> None:
    op.drop_column('user_profile', 'exploration_preference')
