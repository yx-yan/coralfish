"""Store where each project folder lives (ADR 0009).

Existing projects keep folder_path NULL: their files stay in <data dir>/workspaces/<id> until the
human moves them. placement defaults to "own".

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06 02:25:49.410634
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A database from before migrations is first fixed up from the current models (app/migrate.py),
    # which already adds the nullable columns; only add what is missing.
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("projects")}
    with op.batch_alter_table("projects", schema=None) as batch_op:
        if "slug" not in existing:
            batch_op.add_column(sa.Column("slug", sa.String(length=60), nullable=True))
        if "placement" not in existing:
            batch_op.add_column(sa.Column("placement", sa.String(length=10), server_default="own", nullable=False))
        if "folder_path" not in existing:
            batch_op.add_column(sa.Column("folder_path", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_column("folder_path")
        batch_op.drop_column("placement")
        batch_op.drop_column("slug")
