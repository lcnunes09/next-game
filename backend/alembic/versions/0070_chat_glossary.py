"""personal chat glossary

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-23

chat_glossary maps a phrase the player uses to one fixed thing the chat
already understands (a library genre, a status, a platform or one game).
Stored per account in the local database, included in the normal backups,
holds no chat text (specs/chat-visible-grounding.md, L2).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0070"
down_revision: Union[str, None] = "0069"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_glossary",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("phrase", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("target", sa.String(60), nullable=True),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "phrase", name="uq_chat_glossary_user_phrase"),
    )
    op.create_index("ix_chat_glossary_id", "chat_glossary", ["id"])
    op.create_index("ix_chat_glossary_user_id", "chat_glossary", ["user_id"])


def downgrade() -> None:
    op.drop_table("chat_glossary")
