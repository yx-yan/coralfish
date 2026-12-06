"""Archive agents (docs/redesign-v2.md 6.4).

An agent removed by the human while it has history keeps its row, disabled, with `archived_at` set.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06 11:27:21.925268
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "archived_at" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("agents")}:
        return
    with op.batch_alter_table("agents", schema=None) as batch_op:
        batch_op.add_column(sa.Column("archived_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agents", schema=None) as batch_op:
        batch_op.drop_column("archived_at")
