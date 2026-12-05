"""Add a conversation thread to messages (docs/redesign-v2.md 6.5).

Existing messages belong to the team thread.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06 03:00:54.292212
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "thread" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("messages")}:
        return
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("thread", sa.String(length=40), server_default="team", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.drop_column("thread")
