"""Plain-dict views of ORM rows for the API and the event stream. Never includes secrets."""

from __future__ import annotations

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


def project(p: Project) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "mode": p.mode,
        "live_acknowledged": p.live_acknowledged,
        "limits": p.limits,
        "repo_path": p.repo_path,
        "permissions": permissions.ceiling(p.permissions),
        "repo_settings": p.repo_settings or {},
        "created_at": iso(p.created_at),
        "updated_at": iso(p.updated_at),
    }


def agent(a: Agent) -> dict[str, Any]:
    return {
        "id": a.id,
        "handle": a.handle,
        "name": a.name,
        "role": a.role,
        "title": a.title,
        "description": a.description,
        "system_prompt": a.system_prompt,
        "cli": effective_cli(a.cli, a.role),
        "cli_model": a.cli_model,
        "provider": a.provider,
        "model": a.model,
        "tools": a.tools,
        "max_output_tokens": a.max_output_tokens,
        "reasoning_effort": a.reasoning_effort,
        "color": a.color,
        "enabled": a.enabled,
        "position": a.position,
        "status": a.status,
        "archived_at": iso(a.archived_at),
        "temporary": a.temporary,
        "workflow_id": a.workflow_id,
        "kept_at": iso(a.kept_at),
    }


def workflow(w: Workflow) -> dict[str, Any]:
    return {
        "id": w.id,
        "goal": w.goal,
        "input_files": w.input_files,
        "status": w.status,
        "phase": w.phase,
        "revision": w.revision,
        "feedback": w.feedback,
        "limits": w.limits,
        "iterations": w.iterations,
        "tokens_in": w.tokens_in if w.tokens_known else None,
        "tokens_out": w.tokens_out if w.tokens_known else None,
        "cost_usd": w.cost_usd if w.cost_known else None,
        "active_seconds": round(w.active_seconds, 1),
        "error": w.error,
        "decision_summary": w.decision_summary,
        "report_path": w.report_path,
        "created_at": iso(w.created_at),
        "updated_at": iso(w.updated_at),
        "completed_at": iso(w.completed_at),
    }


def task(t: Task) -> dict[str, Any]:
    return {
        "id": t.id,
        "workflow_id": t.workflow_id,
        "key": t.key,
        "revision": t.revision,
        "title": t.title,
        "description": t.description,
        "assignee_id": t.assignee_id,
        "status": t.status,
        "priority": t.priority,
        "depends_on": t.depends_on,
        "acceptance_criteria": t.acceptance_criteria,
        "input": t.input,
        "output": t.output,
        "output_data": t.output_data,
        "grants": t.grants,
        "feedback": t.feedback,
        "attempts": t.attempts,
        "error": t.error,
        "created_at": iso(t.created_at),
        "updated_at": iso(t.updated_at),
    }


def approval(a: Approval) -> dict[str, Any]:
    return {
        "id": a.id,
        "workflow_id": a.workflow_id,
        "task_id": a.task_id,
        "agent_id": a.agent_id,
        "kind": a.kind,
        "title": a.title,
        "proposed_action": a.proposed_action,
        "reason": a.reason,
        "alternatives": a.alternatives,
        "expected_outcome": a.expected_outcome,
        "risk": a.risk,
        "risk_level": a.risk_level,
        "estimated_cost": a.estimated_cost,
        "payload": a.payload,
        "status": a.status,
        "decision_note": a.decision_note,
        "decided_at": iso(a.decided_at),
        "created_at": iso(a.created_at),
    }


def message(m: Message) -> dict[str, Any]:
    return {
        "id": m.id,
        "workflow_id": m.workflow_id,
        "task_id": m.task_id,
        "author_type": m.author_type,
        "agent_id": m.agent_id,
        "kind": m.kind,
        "content": m.content,
        "data": m.data,
        "status": m.status,
        "simulated": m.simulated,
        "thread": m.thread,
        "created_at": iso(m.created_at),
    }


def memory(m: MemoryItem) -> dict[str, Any]:
    return {
        "id": m.id,
        "kind": m.kind,
        "title": m.title,
        "content": m.content,
        "status": m.status,
        "source": m.source,
        "workflow_id": m.workflow_id,
        "task_id": m.task_id,
        "created_at": iso(m.created_at),
        "updated_at": iso(m.updated_at),
    }


def activity(e: ActivityEvent) -> dict[str, Any]:
    return {
        "id": e.id,
        "workflow_id": e.workflow_id,
        "task_id": e.task_id,
        "actor": e.actor,
        "type": e.type,
        "summary": e.summary,
        "data": e.data,
        "created_at": iso(e.created_at),
    }


def manual_request(m: ManualRequest) -> dict[str, Any]:
    return {
        "id": m.id,
        "workflow_id": m.workflow_id,
        "task_id": m.task_id,
        "agent_id": m.agent_id,
        "purpose": m.purpose,
        "target": m.target,
        "reason": m.reason,
        "prompt": m.prompt,
        "status": m.status,
        "reply": m.reply,
        "error": m.error,
        "message_id": m.message_id,
        "created_at": iso(m.created_at),
        "updated_at": iso(m.updated_at),
    }


def job(j: Job) -> dict[str, Any]:
    return {
        "id": j.id,
        "workflow_id": j.workflow_id,
        "task_id": j.task_id,
        "agent_id": j.agent_id,
        "kind": j.kind,
        "round": j.round,
        "command": j.command,
        "args": j.args,
        "argv": j.argv,
        "reason": j.reason,
        "branch": j.branch,
        "limits": j.limits,
        "status": j.status,
        "approval_id": j.approval_id,
        "exit_code": j.exit_code,
        "duration_s": j.duration_s,
        "peak_mem_mb": j.peak_mem_mb,
        "log_tail": j.log_tail,
        "error": j.error,
        "created_at": iso(j.created_at),
        "started_at": iso(j.started_at),
        "finished_at": iso(j.finished_at),
    }
