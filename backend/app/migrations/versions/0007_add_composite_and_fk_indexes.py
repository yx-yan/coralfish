"""Add composite and foreign-key indexes for hot queries.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06 15:20:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

INDEXES: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_tasks_assignee_id", "tasks", ["assignee_id"]),
    ("ix_approvals_task_id", "approvals", ["task_id"]),
    ("ix_approvals_agent_id", "approvals", ["agent_id"]),
    ("ix_approvals_project_status", "approvals", ["project_id", "status"]),
    ("ix_messages_workflow_id", "messages", ["workflow_id"]),
    ("ix_messages_task_id", "messages", ["task_id"]),
    ("ix_messages_agent_id", "messages", ["agent_id"]),
    ("ix_messages_project_thread_created", "messages", ["project_id", "thread", "created_at"]),
    ("ix_messages_project_agent_status_created", "messages", ["project_id", "agent_id", "status", "created_at"]),
    ("ix_model_calls_workflow_id", "model_calls", ["workflow_id"]),
    ("ix_model_calls_agent_id", "model_calls", ["agent_id"]),
    ("ix_manual_requests_workflow_id", "manual_requests", ["workflow_id"]),
    ("ix_manual_requests_task_id", "manual_requests", ["task_id"]),
    ("ix_manual_requests_agent_id", "manual_requests", ["agent_id"]),
    ("ix_manual_requests_project_status", "manual_requests", ["project_id", "status"]),
    ("ix_jobs_task_id", "jobs", ["task_id"]),
    ("ix_jobs_agent_id", "jobs", ["agent_id"]),
    ("ix_jobs_status", "jobs", ["status"]),
)


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    by_table = {t: {i["name"] for i in insp.get_indexes(t)} for t in {t for _, t, _ in INDEXES}}
    for name, table, cols in INDEXES:
        if name not in by_table[table]:
            op.create_index(name, table, cols, unique=False)


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
