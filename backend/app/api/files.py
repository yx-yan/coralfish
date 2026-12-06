"""Project files and the attached repository (read-only)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from app.api.deps import (
    Ctx,
    _download,
)
from app.services.context import AppContext
from app.services.repo import (
    RepoView,
)
from app.services.workspace import TEXT_SUFFIXES, sanitize_filename

router = APIRouter()


# ---- files ------------------------------------------------------------------------------------
@router.get("/projects/{pid}/files")
def list_files(pid: str, ctx: Ctx) -> list[dict[str, Any]]:
    return [e.__dict__ for e in ctx.workspace(pid).list()]


@router.get("/projects/{pid}/files/content")
def file_content(pid: str, path: str, ctx: Ctx) -> dict[str, Any]:
    ws = ctx.workspace(pid)
    target = ws.resolve(path)
    if target.suffix.lower() not in TEXT_SUFFIXES:
        if not target.is_file():
            raise HTTPException(404, "File not found.")
        return {"path": ws.rel(target), "text": None, "binary": True, "size": target.stat().st_size}
    text, truncated = ws.read_text(path)
    out = {"path": ws.rel(target), "text": text, "truncated": truncated, "binary": False}
    if target.suffix.lower() == ".pdf":
        out["extracted"] = True  # text taken from the PDF; the original is a download
    return out


@router.get("/projects/{pid}/files/raw")
def file_raw(pid: str, path: str, ctx: Ctx) -> Response:
    # Always a download, so uploaded HTML/SVG can never run in the app's origin.
    return _download(ctx.workspace(pid).read_bytes(path), sanitize_filename(path), "application/octet-stream")


@router.post("/projects/{pid}/files", status_code=201)
async def upload_file(
    pid: str,
    ctx: Ctx,
    file: UploadFile = File(...),
    folder: str = Form("context"),
    overwrite: bool = Form(False),
) -> dict[str, Any]:
    limit = ctx.settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is larger than {ctx.settings.max_upload_mb} MB.")
    name = sanitize_filename(file.filename or "upload")
    rel = await asyncio.to_thread(
        ctx.workspace(pid).write_bytes, f"{folder.strip('/')}/{name}", data, overwrite=overwrite
    )
    with ctx.tx() as s:
        ctx.activity(s, pid, "human", "file.uploaded", f"Uploaded {rel}")
        ctx.emit(s, pid, "files.updated", {})
    return {"path": rel, "size": len(data)}


@router.delete("/projects/{pid}/files", status_code=204)
def delete_file(pid: str, path: str, ctx: Ctx) -> Response:
    ctx.workspace(pid).delete(path)
    with ctx.tx() as s:
        ctx.activity(s, pid, "human", "file.deleted", f"Deleted {path}")
        ctx.emit(s, pid, "files.updated", {})
    return Response(status_code=204)


# ---- attached repository (read-only) -----------------------------------------------------------
def _repo(ctx: AppContext, pid: str) -> RepoView:
    with ctx.project_tx(pid) as (s, _):
        repo = ctx.repo(s, pid)
    if repo is None:
        raise HTTPException(404, "No repository is attached to this project.")
    return repo


@router.get("/projects/{pid}/repo")
def repo_info(pid: str, ctx: Ctx) -> dict[str, Any]:
    repo = _repo(ctx, pid)
    return {"path": str(repo.root), "name": repo.name, "files": len(repo.files())}


@router.get("/projects/{pid}/repo/list")
def repo_list(pid: str, ctx: Ctx, path: str = "") -> dict[str, Any]:
    entries, truncated = _repo(ctx, pid).list(path)
    return {"entries": [e.__dict__ for e in entries], "truncated": truncated}


@router.get("/projects/{pid}/repo/content")
def repo_content(pid: str, path: str, ctx: Ctx) -> dict[str, Any]:
    text, truncated = _repo(ctx, pid).read_text(path, max_bytes=200_000)
    return {"path": path, "text": text, "truncated": truncated}
