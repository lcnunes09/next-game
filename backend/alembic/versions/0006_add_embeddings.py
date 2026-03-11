"""Add embedding column to game_reviews

Revision ID: 0006
Revises: 0005
Create Date: 2026-03-08
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    # Add embedding column (stores serialised numpy float32 array as bytes)
    conn = op.get_bind()
    cols = [row[0] for row in conn.execute(
        sa.text("SELECT column_name FROM information_schema.columns WHERE table_name='game_reviews'")
    )]
    if "embedding" not in cols:
        op.add_column("game_reviews", sa.Column("embedding", sa.LargeBinary, nullable=True))


def downgrade():
    op.drop_column("game_reviews", "embedding")
