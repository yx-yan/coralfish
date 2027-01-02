"""Staffed agents (ADR 0010).

An agent the Manager proposed is temporary: it belongs to the workflow that created it and is archived
when that workflow ends, unless the human keeps it. Existing agents are permanent.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06 12:30:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A database adopted from before migrations already has the nullable ones (see 0003).
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("agents")}
    with op.batch_alter_table("agents", schema=None) as batch_op:
        if "temporary" not in existing:
            batch_op.add_column(sa.Column("temporary", sa.Boolean(), server_default=sa.false(), nullable=False))
        if "workflow_id" not in existing:
            batch_op.add_column(sa.Column("workflow_id", sa.String(), nullable=True))
        if "kept_at" not in existing:
            batch_op.add_column(sa.Column("kept_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agents", schema=None) as batch_op:
        batch_op.drop_column("kept_at")
        batch_op.drop_column("workflow_id")
        batch_op.drop_column("temporary")
