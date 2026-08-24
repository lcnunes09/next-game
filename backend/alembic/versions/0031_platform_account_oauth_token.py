"""store an OAuth refresh token per platform account

Revision ID: 0031
Revises: 0030
Create Date: 2026-08-24

Steam needs no per-user token: its Web API takes one server-side key and a
public SteamID. Xbox does — reading a library requires a Microsoft OAuth2
token belonging to that account, and the refresh token is what lets a
background sync run later without the user signing in again.

The column is deliberately on platform_accounts rather than users: it belongs
to one linked account, and PlayStation will need the same thing.

Stored as-is, not encrypted. This is a single-user app whose database already
holds the library it protects, and adding a key would mean another secret to
manage for no gain against an attacker who already has the database. Worth
revisiting if NextGame ever becomes multi-user or hosted.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: Union[str, None] = "0030"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("platform_accounts", sa.Column("oauth_token", sa.Text(), nullable=True))
    op.add_column(
        "platform_accounts",
        sa.Column("oauth_expires_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("platform_accounts", "oauth_expires_at")
    op.drop_column("platform_accounts", "oauth_token")
