"""Add user_wishlist table for discover pin/wishlist

Revision ID: 0008
Revises: 0007
Create Date: 2026-03-12

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    if "user_wishlist" in insp.get_table_names():
        return
    op.create_table(
        "user_wishlist",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["game_id"], ["games.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "game_id", name="uq_user_wishlist"),
    )
    op.create_index("ix_user_wishlist_user_id", "user_wishlist", ["user_id"])


def downgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    if "user_wishlist" not in insp.get_table_names():
        return
    op.drop_index("ix_user_wishlist_user_id", table_name="user_wishlist")
    op.drop_table("user_wishlist")
