"""Plain-dict views of ORM rows for the API and the event stream. Never includes secrets."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app import permissions
from app.agents import effective_cli
from app.models import (
    ActivityEvent,
    Agent,
    Approval,
    Job,
    ManualRequest,
    MemoryItem,
    Message,
    Project,
    Task,
    Workflow,
    iso,
)


def _dump(row: Any, *, drop: tuple[str, ...] = ("project_id",), **overrides: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in row.__table__.columns:
        name = col.name
        if name in drop or name in overrides:
            continue
        val = getattr(row, name)
        out[name] = iso(val) if isinstance(val, datetime) else val
    out.update(overrides)
    return out


def project(p: Project) -> dict[str, Any]:
    return _dump(
        p,
        drop=("slug", "placement", "folder_path"),
        permissions=permissions.ceiling(p.permissions),
        repo_settings=p.repo_settings or {},
    )


def agent(a: Agent) -> dict[str, Any]:
    return _dump(a, drop=("project_id", "created_at", "updated_at"), cli=effective_cli(a.cli, a.role))


def workflow(w: Workflow) -> dict[str, Any]:
    return _dump(
        w,
        drop=("project_id", "tokens_known", "cost_known"),
        tokens_in=w.tokens_in if w.tokens_known else None,
        tokens_out=w.tokens_out if w.tokens_known else None,
        cost_usd=w.cost_usd if w.cost_known else None,
        active_seconds=round(w.active_seconds, 1),
    )


def task(t: Task) -> dict[str, Any]:
    return _dump(t)


def approval(a: Approval) -> dict[str, Any]:
    return _dump(a, drop=("project_id", "updated_at"))


def message(m: Message) -> dict[str, Any]:
    return _dump(m)


def memory(m: MemoryItem) -> dict[str, Any]:
    return _dump(m)


def activity(e: ActivityEvent) -> dict[str, Any]:
    return _dump(e)


def manual_request(m: ManualRequest) -> dict[str, Any]:
    return _dump(m, drop=("project_id", "kind", "context"))


def job(j: Job) -> dict[str, Any]:
    return _dump(j, drop=("project_id", "cwd", "out_dir", "updated_at"))
