"""repair a missing autopilot round

0009 used to skip `autopilot_round` in a database that already had `done_when`, and still marked it
as upgraded; every workflow query then failed.

Revision ID: 0010
Revises: 0009
Create Date: 2027-01-02 23:10:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "autopilot_round" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("workflows")}:
        return
    with op.batch_alter_table("workflows", schema=None) as batch_op:
        batch_op.add_column(sa.Column("autopilot_round", sa.Integer(), server_default="0", nullable=False))


def downgrade() -> None:
    pass  # the column belongs to 0009
