"""add recommendation tracking events and game features phase 0a

Revision ID: 0018
Revises: 0014
Create Date: 2026-03-14 16:26:36.045150

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0018'
down_revision: Union[str, None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Phase 0A: Add recommendation tracking events and game features
    
    # Create tracking tables
    op.create_table('recommendation_delivered',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('game_id', sa.Integer(), nullable=False),
    sa.Column('rank_position', sa.Integer(), nullable=False),
    sa.Column('recommendation_batch_id', sa.String(length=64), nullable=False),
    sa.Column('model_version', sa.String(length=32), nullable=False),
    sa.Column('ranking_config_version', sa.String(length=32), nullable=False),
    sa.Column('delivered_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['game_id'], ['games.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_rec_delivered_batch_id', 'recommendation_delivered', ['recommendation_batch_id'], unique=False)
    op.create_index('ix_rec_delivered_user_id', 'recommendation_delivered', ['user_id'], unique=False)
    op.create_index(op.f('ix_recommendation_delivered_id'), 'recommendation_delivered', ['id'], unique=False)
    op.create_index(op.f('ix_recommendation_delivered_recommendation_batch_id'), 'recommendation_delivered', ['recommendation_batch_id'], unique=False)
    
    op.create_table('recommendation_interacted',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('delivered_id', sa.Integer(), nullable=False),
    sa.Column('interaction_type', sa.String(length=20), nullable=False),
    sa.Column('interacted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['delivered_id'], ['recommendation_delivered.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_rec_interacted_delivered_id', 'recommendation_interacted', ['delivered_id'], unique=False)
    op.create_index('ix_rec_interacted_type', 'recommendation_interacted', ['interaction_type'], unique=False)
    op.create_index(op.f('ix_recommendation_interacted_id'), 'recommendation_interacted', ['id'], unique=False)
    
    op.create_table('recommendation_viewed',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('delivered_id', sa.Integer(), nullable=False),
    sa.Column('viewed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['delivered_id'], ['recommendation_delivered.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('delivered_id', name='uq_rec_viewed_delivered')
    )
    op.create_index('ix_rec_viewed_delivered_id', 'recommendation_viewed', ['delivered_id'], unique=False)
    op.create_index(op.f('ix_recommendation_viewed_id'), 'recommendation_viewed', ['id'], unique=False)
    
    # Add game features for recommendation system
    op.add_column('games', sa.Column('steam_tags', sa.ARRAY(sa.String()), nullable=True))
    op.add_column('games', sa.Column('popularity_score', sa.Float(), nullable=True))
    op.add_column('games', sa.Column('review_sentiment_score', sa.Float(), nullable=True))


def downgrade() -> None:
    # Phase 0A: Remove game features and tracking tables
    op.drop_column('games', 'review_sentiment_score')
    op.drop_column('games', 'popularity_score')
    op.drop_column('games', 'steam_tags')
    
    op.drop_index(op.f('ix_recommendation_viewed_id'), table_name='recommendation_viewed')
    op.drop_index('ix_rec_viewed_delivered_id', table_name='recommendation_viewed')
    op.drop_table('recommendation_viewed')
    
    op.drop_index(op.f('ix_recommendation_interacted_id'), table_name='recommendation_interacted')
    op.drop_index('ix_rec_interacted_type', table_name='recommendation_interacted')
    op.drop_index('ix_rec_interacted_delivered_id', table_name='recommendation_interacted')
    op.drop_table('recommendation_interacted')
    
    op.drop_index(op.f('ix_recommendation_delivered_recommendation_batch_id'), table_name='recommendation_delivered')
    op.drop_index(op.f('ix_recommendation_delivered_id'), table_name='recommendation_delivered')
    op.drop_index('ix_rec_delivered_user_id', table_name='recommendation_delivered')
    op.drop_index('ix_rec_delivered_batch_id', table_name='recommendation_delivered')
    op.drop_table('recommendation_delivered')
