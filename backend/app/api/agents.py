"""Agents: create, edit, archive and restore, their status and work log."""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.deps import (
    _HANDLE,
    _LIVE_TASK,
    _MD_MARKS,
    _NEW_AGENT_PROVIDER,
    _OPEN_TASK,
    Ctx,
    _owned,
)
from app.models import (
    Agent,
    Approval,
    Job,
    ManualRequest,
    Message,
    ModelCall,
    Task,
    Workflow,
    iso,
    utcnow,
)
from app.services import canvas as canvas_service
from app.services import projects as folders
from app.services import serialize, worklog
from app.services.context import AppContext
from app.tools import TOOLS

router = APIRouter()


# ---- agents -----------------------------------------------------------------------------------
class AgentBody(BaseModel):
    handle: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    role: Literal["manager", "researcher", "reviewer", "custom"] | None = None
    title: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    system_prompt: str | None = Field(default=None, max_length=20000)
    cli: Literal["claude_code", "codex_cli", "antigravity_cli", "gemini_cli", "manual"] | None = None
    cli_model: str | None = Field(default=None, max_length=80)
    provider: str | None = None
    model: str | None = Field(default=None, min_length=1, max_length=80)
    tools: list[str] | None = None
    max_output_tokens: int | None = Field(default=None, ge=256, le=128000)
    reasoning_effort: Literal["low", "high", "max"] | None = None
    color: str | None = Field(default=None, max_length=20)
    enabled: bool | None = None


def _apply_agent(ctx: AppContext, s: Any, a: Agent, body: AgentBody) -> None:
    if a.archived_at is not None:
        raise HTTPException(409, "The agent is archived. Restore it first.")
    data = body.model_dump(exclude_unset=True)
    if "handle" in data:
        h = (data["handle"] or "").lower()
        if not _HANDLE.match(h):
            raise HTTPException(400, "Handle must be 2-40 lowercase letters, digits, '-' or '_'.")
        clash = s.scalar(select(Agent.id).where(Agent.project_id == a.project_id, Agent.handle == h, Agent.id != a.id))
        if clash:
            raise HTTPException(409, f"Handle '@{h}' is already used in this project.")
        data["handle"] = h
    if "provider" in data and data["provider"] not in {p["id"] for p in ctx.providers.status()}:
        raise HTTPException(400, f"Unknown provider '{data['provider']}'.")
    if "cli_model" in data:
        data["cli_model"] = (data["cli_model"] or "").strip() or None
        if data["cli_model"] and not re.fullmatch(r"[A-Za-z0-9._:\-\[\]]{1,80}", data["cli_model"]):
            raise HTTPException(400, "CLI model must be a model alias or id (letters, digits, . _ : - [ ]).")
    if "tools" in data:
        bad = [t for t in data["tools"] if t not in TOOLS or TOOLS[t].risk == "disabled"]
        if bad:
            raise HTTPException(400, f"Tools not available: {', '.join(bad)}")
    for k, v in data.items():
        setattr(a, k, v)


def _first_plain_line(text: str) -> str:
    """The first line of a reply that is not a quote, without Markdown marks."""
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith(">") and (plain := _MD_MARKS.sub("", line).strip()):
            return plain
    return ""


def _segment(status: str) -> str:
    if status == "completed":
        return "done"
    if status in _LIVE_TASK:
        return "live"
    return "stopped" if status in ("failed", "cancelled") else "todo"


@router.get("/projects/{pid}/agents/status")
def agents_status(pid: str, ctx: Ctx) -> list[dict[str, Any]]:
    """Level 1 and 2 status of each enabled agent (docs/redesign-v2.md 6.3), from stored records."""
    out = []
    with ctx.project_tx(pid) as (s, _):
        wf = s.scalars(
            select(Workflow).where(Workflow.project_id == pid).order_by(Workflow.created_at.desc()).limit(1)
        ).first()
        tasks = sorted(
            s.scalars(select(Task).where(Task.workflow_id == wf.id)) if wf else [], key=lambda t: (len(t.key), t.key)
        )
        approvals = list(s.scalars(select(Approval).where(Approval.project_id == pid, Approval.status == "pending")))
        manual = list(
            s.scalars(
                select(ManualRequest.agent_id).where(ManualRequest.project_id == pid, ManualRequest.status == "pending")
            )
        )
        agents = list(
            s.scalars(select(Agent).where(Agent.project_id == pid, Agent.enabled.is_(True)).order_by(Agent.position))
        )
        newest = (
            select(Message.agent_id, func.max(Message.created_at).label("at"))
            .where(Message.project_id == pid, Message.status == "complete", Message.agent_id.is_not(None))
            .group_by(Message.agent_id)
            .subquery()
        )
        last_msgs = {
            aid: (content, at)
            for aid, content, at in s.execute(
                select(Message.agent_id, Message.content, Message.created_at)
                .join(
                    newest,
                    (Message.agent_id == newest.c.agent_id) & (Message.created_at == newest.c.at),
                )
                .where(Message.project_id == pid, Message.status == "complete")
            )
        }
        for a in agents:
            mine = [t for t in tasks if t.assignee_id == a.id]
            gates = [x for x in approvals if x.agent_id == a.id]
            waits = [canvas_service.headline(x) for x in gates] + ["Relay a prompt" for m in manual if m == a.id]
            live = next((t for t in mine if t.status in _LIVE_TASK), None)
            if waits:
                status, now = "needs", waits[0]
            elif a.status == "working" or live is not None:
                status = "working"
                if live is not None:
                    now = f"{live.key} · {live.title}"
                elif a.role == "manager" and wf is not None and wf.status == "running":
                    now = wf.phase.replace("_", " ").capitalize()
                else:
                    now = "Replying"
            else:
                status, now = "idle", None
            finished = [t for t in mine if t.status == "completed"]
            last_task = max(finished, key=lambda t: t.updated_at) if finished else None
            msg = last_msgs.get(a.id)
            if last_task is not None and (msg is None or last_task.updated_at >= msg[1]):
                last = {"text": f"{last_task.key} · {last_task.title}", "at": iso(last_task.updated_at)}
            elif msg is not None and (line := _first_plain_line(msg[0])):
                last = {"text": line[:120], "at": iso(msg[1])}
            else:
                last = None
            focus = canvas_service.focus_ref(s, a, live, gates[0] if gates else None, wf) if status != "idle" else None
            out.append(
                {
                    "id": a.id,
                    "status": status,
                    "now": now,
                    "segments": [_segment(t.status) for t in mine],
                    "last": last,
                    "focus": focus,
                }
            )
    return out


@router.get("/projects/{pid}/agents/{aid}/worklog")
def agent_worklog(pid: str, aid: str, ctx: Ctx, workflow_id: str | None = Query(None, max_length=40)) -> dict:
    with ctx.tx() as s:
        return worklog.build(ctx, s, pid, _owned(s.get(Agent, aid), pid, "Agent"), workflow_id)


@router.get("/projects/{pid}/agents")
def list_agents(pid: str, ctx: Ctx, archived: bool = False) -> list[dict[str, Any]]:
    with ctx.project_tx(pid) as (s, _):
        q = select(Agent).where(Agent.project_id == pid)
        if not archived:
            q = q.where(Agent.archived_at.is_(None))
        return [serialize.agent(a) for a in s.scalars(q.order_by(Agent.position))]


def _free_handle(s: Any, pid: str, name: str) -> str:
    base = folders.slugify(name)[:36].strip("-")
    if base.startswith("project-") or len(base) < 2:
        base = "agent"
    taken = set(s.scalars(select(Agent.handle).where(Agent.project_id == pid)))
    h, n = base, 2
    while h in taken:
        h, n = f"{base}-{n}", n + 1
    return h


def _agent_event(ctx: AppContext, s: Any, a: Agent, verb: str, msg: str | None = None) -> None:
    ctx.activity(s, a.project_id, "human", f"agent.{verb}", msg or f"Agent @{a.handle} {verb}")
    ctx.emit(s, a.project_id, "agent.updated", {"id": a.id})


@router.post("/projects/{pid}/agents", status_code=201)
def create_agent(pid: str, body: AgentBody, ctx: Ctx) -> dict[str, Any]:
    if not body.name:
        raise HTTPException(400, "name is required.")
    with ctx.project_tx(pid) as (s, _):
        # Positions are never reused, so an agent keeps its mark after another one is archived.
        n = s.scalar(select(func.max(Agent.position)).where(Agent.project_id == pid))
        a = Agent(
            project_id=pid,
            handle="tmp",
            name="tmp",
            role=body.role or "custom",
            provider="mock",
            model="mock",
            tools=["workspace.read_file", "workspace.write_note"],
            position=0 if n is None else n + 1,
        )
        s.add(a)
        s.flush()
        body.handle = body.handle or _free_handle(s, pid, body.name)
        if not body.provider:
            body.provider = _NEW_AGENT_PROVIDER[0]
            body.model = body.model or _NEW_AGENT_PROVIDER[1]
        if not body.model:
            raise HTTPException(400, "model is required with a provider.")
        _apply_agent(ctx, s, a, body)
        _agent_event(ctx, s, a, "created")
        return serialize.agent(a)


@router.patch("/projects/{pid}/agents/{aid}")
def patch_agent(pid: str, aid: str, body: AgentBody, ctx: Ctx) -> dict[str, Any]:
    with ctx.tx() as s:
        a = _owned(s.get(Agent, aid), pid, "Agent")
        _apply_agent(ctx, s, a, body)
        _agent_event(ctx, s, a, "updated")
        return serialize.agent(a)


def _count(s: Any, model: Any, *cond: Any) -> int:
    return s.scalar(select(func.count()).select_from(model).where(*cond)) or 0


def _removal_blocker(s: Any, a: Agent) -> str | None:
    if a.status != "idle":
        return f"@{a.handle} is working. Wait until it finishes."
    if _count(s, Approval, Approval.agent_id == a.id, Approval.status == "pending") or _count(
        s, ManualRequest, ManualRequest.agent_id == a.id, ManualRequest.status == "pending"
    ):
        return f"@{a.handle} has a decision or Manual prompt waiting for you."
    open_tasks = s.scalar(
        select(func.count())
        .select_from(Task)
        .join(Workflow, Task.workflow_id == Workflow.id)
        .where(
            Task.assignee_id == a.id,
            Task.status.in_(_OPEN_TASK),
            Workflow.status.in_(("running", "waiting_approval", "paused")),
        )
    )
    if open_tasks:
        return f"@{a.handle} has unfinished tasks. Stop the workflow or let it finish."
    if a.role == "manager" and not _count(
        s,
        Agent,
        Agent.project_id == a.project_id,
        Agent.id != a.id,
        Agent.role == "manager",
        Agent.enabled.is_(True),
        Agent.archived_at.is_(None),
    ):
        return "A project needs a manager. Give another agent the manager role first."
    return None


def _has_history(s: Any, a: Agent) -> bool:
    checks = [
        select(Message.id).where(
            Message.project_id == a.project_id, or_(Message.agent_id == a.id, Message.thread == a.id)
        ),
        select(Task.id).where(Task.assignee_id == a.id),
        select(Approval.id).where(Approval.agent_id == a.id),
        select(ManualRequest.id).where(ManualRequest.agent_id == a.id),
        select(Job.id).where(Job.agent_id == a.id),
        select(ModelCall.id).where(ModelCall.project_id == a.project_id, ModelCall.agent_id == a.id),
    ]
    return any(s.scalar(q.limit(1)) is not None for q in checks)


@router.delete("/projects/{pid}/agents/{aid}")
def remove_agent(pid: str, aid: str, ctx: Ctx) -> dict[str, Any]:
    """Archive an agent with history; delete one without. Refused while it is busy or the last manager."""
    with ctx.tx() as s:
        a = _owned(s.get(Agent, aid), pid, "Agent")
        if a.archived_at is not None:
            return {"id": a.id, "result": "archived"}
        if why := _removal_blocker(s, a):
            raise HTTPException(409, why)
        if _has_history(s, a):
            a.archived_at, a.enabled = utcnow(), False
            result = "archived"
        else:
            s.delete(a)
            result = "deleted"
        _agent_event(ctx, s, a, result)
        return {"id": aid, "result": result}


@router.post("/projects/{pid}/agents/{aid}/{action}")
def restore_or_keep_agent(pid: str, aid: str, action: Literal["restore", "keep"], ctx: Ctx) -> dict[str, Any]:
    """restore: bring back an archived agent (a staffed one is then kept). keep: make a temporary agent
    the Manager staffed a permanent team member (ADR 0010 section 4)."""
    with ctx.tx() as s:
        a = _owned(s.get(Agent, aid), pid, "Agent")
        if (a.archived_at is not None) if action == "restore" else a.temporary:
            if a.temporary:
                a.temporary, a.kept_at = False, utcnow()
            a.archived_at, a.enabled = None, True
            _agent_event(ctx, s, a, "restored" if action == "restore" else "kept")
        return serialize.agent(a)
