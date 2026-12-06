"""The project canvas (ADR 0009)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import (
    Ctx,
    _project,
)
from app.models import (
    Project,
)
from app.services import canvas as canvas_service
from app.services.context import AppContext

router = APIRouter()


class CanvasPut(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    canvas: dict[str, Any]


def _folder_or_409(ctx: AppContext, p: Project) -> Path:
    folder = ctx.project_folder(p)
    if not folder.is_dir():
        raise HTTPException(409, "The project folder is missing.")
    return folder


@router.get("/projects/{pid}/canvas")
def get_canvas(pid: str, ctx: Ctx) -> dict[str, Any]:
    with ctx.project_tx(pid) as (s, p):
        _folder_or_409(ctx, p)
        state = canvas_service.load(ctx.canvas_home(p), p.name)
        return {
            "version": state.version,
            "error": state.error,
            "canvas": state.canvas,
            "views": canvas_service.views(ctx, s, pid, state.canvas),
        }


@router.put("/projects/{pid}/canvas")
def put_canvas(pid: str, body: CanvasPut, ctx: Ctx) -> dict[str, Any]:
    """The human moves, resizes, groups or removes cards. Refused when stale (409)."""
    p = _project(ctx, pid)
    _folder_or_409(ctx, p)
    version = canvas_service.replace(ctx.canvas_home(p), body.canvas, body.version, p.name)
    ctx.bus.publish(pid, "canvas.updated", {"version": version})
    return {"version": version}
