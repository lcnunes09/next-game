"""add user profile review and feedback tables phase 1

Revision ID: 0019
Revises: 0018
Create Date: 2026-03-14 16:46:04.933657

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0019'
down_revision: Union[str, None] = '0018'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Phase 1: Add user preference tables
    
    # UserProfile table
    op.create_table('user_profile',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('questionnaire_responses', sa.Text(), nullable=True),
    sa.Column('taste_description', sa.Text(), nullable=True),
    sa.Column('questionnaire_completed_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_index(op.f('ix_user_profile_id'), 'user_profile', ['id'], unique=False)
    op.create_index('ix_user_profile_user_id', 'user_profile', ['user_id'], unique=False)
    
    # UserReview table
    op.create_table('user_review',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('game_id', sa.Integer(), nullable=False),
    sa.Column('review_text', sa.Text(), nullable=False),
    sa.Column('rating', sa.Integer(), nullable=True),
    sa.Column('would_recommend', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['game_id'], ['games.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'game_id', name='uq_user_review')
    )
    op.create_index('ix_user_review_game_id', 'user_review', ['game_id'], unique=False)
    op.create_index(op.f('ix_user_review_id'), 'user_review', ['id'], unique=False)
    op.create_index('ix_user_review_user_id', 'user_review', ['user_id'], unique=False)
    
    # UserGameFeedback table
    op.create_table('user_game_feedback',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('game_id', sa.Integer(), nullable=False),
    sa.Column('feedback_type', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['game_id'], ['games.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'game_id', name='uq_user_game_feedback')
    )
    op.create_index('ix_user_game_feedback_game_id', 'user_game_feedback', ['game_id'], unique=False)
    op.create_index(op.f('ix_user_game_feedback_id'), 'user_game_feedback', ['id'], unique=False)
    op.create_index('ix_user_game_feedback_user_id', 'user_game_feedback', ['user_id'], unique=False)


def downgrade() -> None:
    # Phase 1: Remove user preference tables
    op.drop_index('ix_user_game_feedback_user_id', table_name='user_game_feedback')
    op.drop_index(op.f('ix_user_game_feedback_id'), table_name='user_game_feedback')
    op.drop_index('ix_user_game_feedback_game_id', table_name='user_game_feedback')
    op.drop_table('user_game_feedback')
    
    op.drop_index('ix_user_review_user_id', table_name='user_review')
    op.drop_index(op.f('ix_user_review_id'), table_name='user_review')
    op.drop_index('ix_user_review_game_id', table_name='user_review')
    op.drop_table('user_review')
    
    op.drop_index('ix_user_profile_user_id', table_name='user_profile')
    op.drop_index(op.f('ix_user_profile_id'), table_name='user_profile')
    op.drop_table('user_profile')
