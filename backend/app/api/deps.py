"""Shared pieces of the REST API: the app context dependency, project lookups and constants."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response

from app.models import (
    Project,
)
from app.services import serialize
from app.services.context import AppContext

_HANDLE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
_LIVE_TASK = ("in_progress", "waiting_approval", "waiting_job")
_OPEN_TASK = ("backlog", "pending", "in_progress", "waiting_approval", "waiting_job", "blocked")
_MD_MARKS = re.compile(r"[*_`#>]+")
ACTIVE_WF = ("running", "waiting_approval", "waiting_job", "waiting_input", "paused")
_NEW_AGENT_PROVIDER = ("deepseek", "deepseek-v4-pro")  # Paid API mode only (off by default)
GatewayId = Literal["claude_code", "codex_cli", "antigravity_cli", "gemini_cli"]


def ctx_dep(request: Request) -> AppContext:
    return request.app.state.ctx


Ctx = Annotated[AppContext, Depends(ctx_dep)]


def _project(ctx: AppContext, pid: str) -> Project:
    with ctx.project_tx(pid) as (_, p):
        return p


def _owned(obj: Any, pid: str, what: str) -> Any:
    if obj is None or obj.project_id != pid:
        raise HTTPException(404, f"{what} not found.")
    return obj


def _project_out(ctx: AppContext, p: Project) -> dict[str, Any]:
    return {**serialize.project(p), "folder": ctx.folder_info(p)}


def _download(body: bytes | str, name: str, media: str) -> Response:
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
