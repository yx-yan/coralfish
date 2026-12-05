"""widen projects.mode to 20 characters

Databases made before "subscription" mode existed have projects.mode as VARCHAR(10). SQLite does not
enforce the length, but the schema should match the model. Batch mode rebuilds the table (with
foreign keys off, see app/migrate.py); on a database that already has 20 it changes nothing visible.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch_op:
        batch_op.alter_column("mode", type_=sa.String(length=20), existing_nullable=False)


def downgrade() -> None:
    pass  # a narrower declared length would change nothing in SQLite
