"""Messages, workflows, Manual Chat replies, tasks and approvals."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import (
    Ctx,
    _download,
    _owned,
    _project,
)
from app.models import (
    ActivityEvent,
    Approval,
    ManualRequest,
    Message,
    Task,
    Workflow,
)
from app.services import export, serialize
from app.services.context import AppContext, normalize_limits

router = APIRouter()


# ---- messages & workflows ---------------------------------------------------------------------
class MessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    mode: Literal["chat", "goal"] = "chat"
    files: list[str] = Field(default_factory=list, max_length=5)
    thread: str = Field(default="team", min_length=1, max_length=40)
    # Autopilot (ADR 0012): what "done" means for a goal; checked after each review.
    done_when: str = Field(default="", max_length=4000)


@router.get("/projects/{pid}/messages")
def list_messages(
    pid: str, ctx: Ctx, limit: int = Query(300, le=1000), thread: str | None = Query(None, max_length=40)
) -> list[dict[str, Any]]:
    with ctx.project_tx(pid) as (s, _):
        q = select(Message).where(Message.project_id == pid)
        if thread:
            q = q.where(Message.thread == thread)
        rows = list(s.scalars(q.order_by(Message.created_at.desc(), Message.id).limit(limit)))
        return [serialize.message(m) for m in reversed(rows)]


@router.post("/projects/{pid}/messages", status_code=201)
async def post_message(pid: str, body: MessageBody, ctx: Ctx) -> dict[str, Any]:
    _project(ctx, pid)
    return ctx.engine.post_message(pid, body.content, body.mode, body.files, body.thread, body.done_when)


@router.get("/projects/{pid}/workflows")
def list_workflows(pid: str, ctx: Ctx) -> list[dict[str, Any]]:
    with ctx.project_tx(pid) as (s, _):
        rows = s.scalars(select(Workflow).where(Workflow.project_id == pid).order_by(Workflow.created_at.desc()))
        return [serialize.workflow(w) for w in rows]


@router.get("/projects/{pid}/workflows/{wid}")
def get_workflow(pid: str, wid: str, ctx: Ctx) -> dict[str, Any]:
    with ctx.tx() as s:
        return serialize.workflow(_owned(s.get(Workflow, wid), pid, "Workflow"))


@router.get("/projects/{pid}/workflows/{wid}/export")
def export_workflow(pid: str, wid: str, ctx: Ctx) -> Response:
    with ctx.tx() as s:
        wf = _owned(s.get(Workflow, wid), pid, "Workflow")
        text, name = export.build(ctx, s, wf), export.filename(wf)
    return _download(text, name, "text/markdown; charset=utf-8")


@router.post("/projects/{pid}/workflows/{wid}/export/save", status_code=201)
def save_workflow_export(pid: str, wid: str, ctx: Ctx) -> dict[str, Any]:
    with ctx.tx() as s:
        wf = _owned(s.get(Workflow, wid), pid, "Workflow")
        text, name = export.build(ctx, s, wf), export.filename(wf)
        path = ctx.workspace(pid).write_text(f"exports/{name}", text, overwrite=True)
        ctx.activity(s, pid, "human", "workflow.exported", f"Exported the workflow to {path}", workflow_id=wid)
        ctx.emit(s, pid, "files.updated", {})
        return {"path": path, "bytes": len(text.encode())}


@router.post("/projects/{pid}/workflows/{wid}/{action}")
async def workflow_action(pid: str, wid: str, action: Literal["pause", "resume", "cancel", "retry"], ctx: Ctx):
    getattr(ctx.engine, action)(pid, wid)
    return get_workflow(pid, wid, ctx)


class LimitsBody(BaseModel):
    limits: dict[str, bool | float]


@router.patch("/projects/{pid}/workflows/{wid}")
def patch_workflow(pid: str, wid: str, body: LimitsBody, ctx: Ctx) -> dict[str, Any]:
    ctx.engine.update_limits(pid, wid, normalize_limits(body.limits))
    return get_workflow(pid, wid, ctx)


# ---- Manual Chat -------------------------------------------------------------------------------
class ManualReply(BaseModel):
    reply: str = Field(min_length=1, max_length=200_000)


def _list(ctx: AppContext, pid: str, model: Any, dump: Any, order: Any, **eq: Any) -> list[dict[str, Any]]:
    """Rows of one project, optionally filtered by equality on columns whose value is not None."""
    with ctx.project_tx(pid) as (s, _):
        stmt = select(model).where(model.project_id == pid)
        for col, val in eq.items():
            if val:
                stmt = stmt.where(getattr(model, col) == val)
        return [dump(x) for x in s.scalars(stmt.order_by(order))]


@router.get("/projects/{pid}/manual")
def list_manual(pid: str, ctx: Ctx, status: str | None = None) -> list[dict[str, Any]]:
    return _list(ctx, pid, ManualRequest, serialize.manual_request, ManualRequest.created_at.desc(), status=status)


@router.post("/projects/{pid}/manual/{mid}/reply")
async def manual_reply(pid: str, mid: str, body: ManualReply, ctx: Ctx) -> dict[str, Any]:
    _project(ctx, pid)
    return ctx.engine.import_manual(pid, mid, body.reply)


# ---- tasks ------------------------------------------------------------------------------------
@router.get("/projects/{pid}/tasks")
def list_tasks(pid: str, ctx: Ctx, workflow_id: str | None = None) -> list[dict[str, Any]]:
    return _list(ctx, pid, Task, serialize.task, Task.created_at, workflow_id=workflow_id)


@router.get("/projects/{pid}/tasks/{tid}")
def get_task(pid: str, tid: str, ctx: Ctx) -> dict[str, Any]:
    with ctx.tx() as s:
        t = _owned(s.get(Task, tid), pid, "Task")
        logs = s.scalars(select(ActivityEvent).where(ActivityEvent.task_id == tid).order_by(ActivityEvent.id))
        return {**serialize.task(t), "logs": [serialize.activity(e) for e in logs]}


# ---- approvals --------------------------------------------------------------------------------
class DecisionBody(BaseModel):
    decision: Literal["approve", "reject", "request_changes"]
    note: str = Field(default="", max_length=5000)
    selection: list[str] | None = Field(default=None, max_length=10)


@router.get("/projects/{pid}/approvals")
def list_approvals(pid: str, ctx: Ctx, status: str | None = None) -> list[dict[str, Any]]:
    return _list(ctx, pid, Approval, serialize.approval, Approval.created_at.desc(), status=status)


@router.post("/projects/{pid}/approvals/{apid}/decision")
async def decide(pid: str, apid: str, body: DecisionBody, ctx: Ctx) -> dict[str, Any]:
    _project(ctx, pid)
    return ctx.engine.decide(pid, apid, body.decision, body.note, body.selection)
