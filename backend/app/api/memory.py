"""Shared memory, the activity log and the per-project SSE stream."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import (
    Ctx,
    _owned,
    _project,
)
from app.models import (
    ActivityEvent,
    MemoryItem,
)
from app.services import serialize

router = APIRouter()


# ---- memory -----------------------------------------------------------------------------------
MemoryKind = Literal["project_context", "finding", "decision", "task_result", "open_question", "lesson"]
MemoryStatus = Literal["confirmed", "agent_inferred", "unverified"]


class MemoryBody(BaseModel):
    kind: MemoryKind = "project_context"
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20000)
    status: MemoryStatus = "confirmed"


class MemoryPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=20000)
    status: MemoryStatus | None = None
    kind: MemoryKind | None = None


@router.get("/projects/{pid}/memory")
def list_memory(pid: str, ctx: Ctx, q: str = "", kind: str | None = None) -> list[dict[str, Any]]:
    with ctx.project_tx(pid) as (s, _):
        return [serialize.memory(m) for m in ctx.memory.search(s, pid, q, kind=kind, limit=500)]


@router.post("/projects/{pid}/memory", status_code=201)
def add_memory(pid: str, body: MemoryBody, ctx: Ctx) -> dict[str, Any]:
    with ctx.project_tx(pid) as (s, _):
        m = ctx.memory.add(s, pid, **body.model_dump(), source="human")
        ctx.emit(s, pid, "memory.updated", {})
        return serialize.memory(m)


@router.patch("/projects/{pid}/memory/{mid}")
def patch_memory(pid: str, mid: str, body: MemoryPatch, ctx: Ctx) -> dict[str, Any]:
    with ctx.tx() as s:
        m = _owned(s.get(MemoryItem, mid), pid, "Memory item")
        data = body.model_dump(exclude_unset=True, exclude_none=True)
        for k, v in data.items():
            setattr(m, k, v)
        if data.get("status") == "confirmed":
            ctx.activity(s, pid, "human", "memory.confirmed", f"Confirmed memory '{m.title}'")
        ctx.emit(s, pid, "memory.updated", {})
        return serialize.memory(m)


@router.delete("/projects/{pid}/memory/{mid}", status_code=204)
def delete_memory(pid: str, mid: str, ctx: Ctx) -> Response:
    with ctx.tx() as s:
        s.delete(_owned(s.get(MemoryItem, mid), pid, "Memory item"))
        ctx.emit(s, pid, "memory.updated", {})
    return Response(status_code=204)


# ---- activity ---------------------------------------------------------------------------------
@router.get("/projects/{pid}/activity")
def list_activity(pid: str, ctx: Ctx, limit: int = Query(200, le=1000), workflow_id: str | None = None):
    with ctx.project_tx(pid) as (s, _):
        stmt = select(ActivityEvent).where(ActivityEvent.project_id == pid)
        if workflow_id:
            stmt = stmt.where(ActivityEvent.workflow_id == workflow_id)
        return [serialize.activity(e) for e in s.scalars(stmt.order_by(ActivityEvent.id.desc()).limit(limit))]


# ---- events (SSE) -----------------------------------------------------------------------------
@router.get("/projects/{pid}/events")
async def events(pid: str, request: Request, ctx: Ctx) -> StreamingResponse:
    _project(ctx, pid)
    q = ctx.bus.subscribe(pid)

    async def gen():
        try:
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=15)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                # Send everything already queued in one write: a token stream becomes a few chunks.
                batch = [payload]
                while not q.empty() and len(batch) < 200:
                    batch.append(q.get_nowait())
                yield "".join(f"data: {p}\n\n" for p in batch)
        finally:
            ctx.bus.unsubscribe(pid, q)

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
