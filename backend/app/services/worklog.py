"""One agent's work log for the v2 Agent focus view (docs/redesign-v2.md 6.3, level 3).

Built only from stored records: the agent's messages (plan, task results, reviews, reads, proposals,
report), the tool calls on its tasks (files written, writes waiting for approval or refused), code
committed and tests run on its branches, its jobs, other approvals it asked for, and its tasks that are
live or still to do. Nothing is inferred beyond what those records say.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import or_, select

from app.models import Agent, Approval, Job, Message, Task, Workflow, iso
from app.services import canvas as canvas_service

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.context import AppContext

PREVIEW = 1500
TEXT = (".md", ".txt", ".csv", ".json", ".py", ".tex", ".yaml", ".yml", ".toml", ".pdf")

_MESSAGE_TITLE = {
    "plan": "Planned the work",
    "review": "Reviewed {task}",
    "read_request": "Read files for {task}",
    "proposal": "Proposed a decision",
    "judge": "Checked whether the goal is done",
    "report": "Wrote the report",
    "task_output": "Finished {task}",
}


def _task_label(t: Task | None) -> str:
    return f"{t.key} · {t.title}" if t else "the task"


def _file_detail(ws: Any, path: str) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "file", "path": path, "exists": False}
    if ws is None:
        return out
    try:
        resolved = ws.resolve(path)
        if resolved.is_file():
            out["exists"] = True
            if path.lower().endswith(TEXT):
                out["preview"], out["truncated"] = ws.read_text(path, max_bytes=PREVIEW)
    except Exception:  # noqa: BLE001 - a missing folder or a bad path shows as missing
        pass
    return out


def _approval_detail(a: Approval) -> dict[str, Any]:
    return {
        "type": "approval",
        "approval_id": a.id,
        "status": a.status,
        "action": a.proposed_action[:2000],
        "reason": a.reason[:1000],
        "risk": a.risk_level,
    }


def build(ctx: AppContext, s: Session, project_id: str, agent: Agent, workflow_id: str | None) -> dict[str, Any]:
    involved = select(Workflow.id).where(
        Workflow.project_id == project_id,
        or_(
            Workflow.id.in_(select(Task.workflow_id).where(Task.assignee_id == agent.id)),
            Workflow.id.in_(select(Message.workflow_id).where(Message.agent_id == agent.id)),
        ),
    )
    workflows = list(s.scalars(select(Workflow).where(Workflow.id.in_(involved)).order_by(Workflow.created_at.desc())))
    wf = next((w for w in workflows if w.id == workflow_id), None) if workflow_id else None
    wf = wf or (workflows[0] if workflows else None)
    out: dict[str, Any] = {
        "workflows": [{"id": w.id, "goal": w.goal, "status": w.status, "at": iso(w.created_at)} for w in workflows],
        "workflow": None,
        "steps": [],
    }
    if wf is None:
        return out
    out["workflow"] = {"id": wf.id, "goal": wf.goal, "status": wf.status}

    tasks = {t.id: t for t in s.scalars(select(Task).where(Task.workflow_id == wf.id))}
    mine = sorted((t for t in tasks.values() if t.assignee_id == agent.id), key=lambda t: (len(t.key), t.key))
    approvals = list(s.scalars(select(Approval).where(Approval.workflow_id == wf.id, Approval.agent_id == agent.id)))
    steps: list[dict[str, Any]] = []

    def add(at: datetime | None, kind: str, title: str, status: str = "done", meta: str = "", detail=None) -> None:
        steps.append(
            {
                "id": f"s{len(steps)}",
                "at": iso(at) if at else None,
                "kind": kind,
                "title": title,
                "status": status,
                "meta": meta,
                "detail": detail,
            }
        )

    # Messages: what the agent said and when.
    answered: dict[str, datetime] = {}
    for m in s.scalars(
        select(Message).where(Message.workflow_id == wf.id, Message.agent_id == agent.id).order_by(Message.created_at)
    ):
        if m.kind not in _MESSAGE_TITLE:
            continue
        task = tasks.get(m.task_id or "")
        if m.kind == "task_output" and task is not None:
            answered[task.id] = m.created_at
        if m.status == "streaming":
            add(m.created_at, "write", f"Writing: {_task_label(task)}", "live")
            continue
        title = _MESSAGE_TITLE[m.kind].format(task=_task_label(task))
        if m.status == "error":
            add(
                m.created_at, "error", f"Failed: {title.lower()}", "stopped", detail={"type": "text", "text": m.content}
            )
            continue
        if m.kind == "read_request" and task is not None:
            rounds = (task.input or {}).get("reads", [])
            paths = [
                str(c.get("args", {}).get("path") or c.get("args", {}).get("query") or "")
                for r in rounds
                for c in r.get("calls", [])
            ]
            add(m.created_at, "read", title, meta=f"{len(paths)} reads", detail={"type": "files", "paths": paths})
            continue
        kind = {"plan": "plan", "review": "review", "judge": "review", "report": "write"}.get(m.kind, "write")
        meta = (task.output_data or {}).get("summary", "")[:140] if task and m.kind == "task_output" else ""
        add(m.created_at, kind, title, meta=meta, detail={"type": "markdown", "text": m.content})

    # Tool calls, code, tests and jobs on the agent's tasks.
    try:
        ws = ctx.workspace(project_id)
    except Exception:  # noqa: BLE001
        ws = None
    pending_tool = {(a.task_id, (a.payload or {}).get("call_index")): a for a in approvals if a.kind == "tool"}
    for t in mine:
        at = answered.get(t.id) or t.updated_at
        for i, call in enumerate((t.output_data or {}).get("tool_calls", []) or []):
            path = str((call.get("args") or {}).get("path", ""))
            state = call.get("state")
            gate = pending_tool.get((t.id, i))
            if state == "executed":
                add(at, "write", f"Wrote {path}", detail=_file_detail(ws, path))
            elif state in ("proposed", "awaiting_approval") and gate is not None and gate.status == "pending":
                add(gate.created_at, "ask", f"Asked to write {path}", "needs", detail=_approval_detail(gate))
            elif state == "rejected":
                add(at, "ask", f"You declined: write {path}", "stopped")
            elif state in ("denied", "failed"):
                add(at, "error", f"Could not write {path}", "stopped", meta=str(call.get("error", ""))[:200])
        code = (t.output_data or {}).get("code") or {}
        if code.get("commit"):
            add(
                at,
                "code",
                f"Changed code on {code.get('branch', 'its branch')}",
                meta=str(code.get("diffstat") or "")[:140],
                detail={"type": "diff", "task_id": t.id},
            )
        tests = code.get("tests") or []
        if tests:
            passed = sum(1 for r in tests if r.get("status") == "passed")
            add(
                at,
                "test",
                f"Ran tests: {passed} of {len(tests)} passed",
                "done" if passed == len(tests) else "stopped",
                detail={"type": "tests", "results": tests},
            )
    for j in s.scalars(select(Job).where(Job.workflow_id == wf.id, Job.agent_id == agent.id).order_by(Job.created_at)):
        live = j.status in ("queued", "running")
        add(
            j.started_at or j.created_at,
            "run",
            f"Ran {j.command}",
            "live" if live else ("done" if j.status == "succeeded" or j.exit_code == 0 else "stopped"),
            meta=j.status,
            detail={
                "type": "job",
                "status": j.status,
                "exit_code": j.exit_code,
                "duration_s": j.duration_s,
                "log_tail": (j.log_tail or "")[-4000:],
                "error": j.error,
            },
        )
    for a in approvals:
        if a.kind == "tool":
            continue
        title = canvas_service.headline(a)
        if a.status == "pending":
            add(a.created_at, "ask", f"Asked: {title}", "needs", detail=_approval_detail(a))
        else:
            verb = {"approved": "You approved", "rejected": "You declined"}.get(a.status, a.status.capitalize())
            add(a.decided_at or a.updated_at, "ask", f"{verb}: {title}", meta=a.decision_note or "")

    # Work in progress and still to do.
    for t in mine:
        if t.status == "in_progress" and t.id not in answered:
            add(t.updated_at, "work", f"Working on {_task_label(t)}", "live")
        elif t.status in ("backlog", "pending", "blocked"):
            add(None, "todo", _task_label(t), "todo")

    steps.sort(key=lambda x: (x["at"] is None, x["at"] or ""))
    for i, st in enumerate(steps):
        st["id"] = f"s{i}"
    out["steps"] = steps
    return out
