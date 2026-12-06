"""Branches written by coding tasks and the jobs that run tests and experiments (ADR 0008)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, or_, select

from app.api.deps import (
    ACTIVE_WF,
    Ctx,
    _owned,
    _project,
)
from app.models import (
    Job,
    Task,
    Workflow,
    iso,
)
from app.services import jobs, serialize, stage, worktree
from app.services.worktree import WorktreeError

router = APIRouter()


# ---- branches written by coding tasks (ADR 0008 step 5) -----------------------------------------
@router.get("/projects/{pid}/branches")
def list_branches(pid: str, ctx: Ctx) -> list[dict[str, Any]]:
    """Every coding task's branch, newest first. SQLite filters the tasks that have one."""
    has_branch = or_(
        func.json_extract(Task.output_data, "$.code.branch").is_not(None),
        func.json_extract(Task.input, "$.code.branch").is_not(None),
    )
    with ctx.project_tx(pid) as (s, _):
        rows = s.execute(
            select(Task, Workflow)
            .join(Workflow, Task.workflow_id == Workflow.id)
            .where(Task.project_id == pid, has_branch)
            .order_by(Task.created_at.desc())
        ).all()
        out = []
        for t, wf in rows:
            code = (t.output_data or {}).get("code") or (t.input or {}).get("code")
            if not code or not code.get("branch"):
                continue
            out.append(
                {
                    "task_id": t.id,
                    "task_key": t.key,
                    "task_title": t.title,
                    "task_status": t.status,
                    "workflow_id": wf.id,
                    "workflow_goal": wf.goal[:200],
                    "workflow_status": wf.status,
                    "assignee_id": t.assignee_id,
                    "branch": code["branch"],
                    "base": code.get("base"),
                    "commit": code.get("commit"),
                    "files": code.get("files") or [],
                    "rejected": code.get("rejected") or [],
                    "diffstat": code.get("diffstat"),
                    "tests": code.get("tests") or [],
                    "present": Path(code["worktree"]).is_dir(),
                    "in_place": bool(code.get("stage")),
                    "applied": code.get("applied") or [],
                    "conflicts": code.get("conflicts") or [],
                    "removed": bool(code.get("removed")),
                    "created_at": iso(t.created_at),
                }
            )
        return out


@router.get("/projects/{pid}/tasks/{tid}/diff")
def task_diff(pid: str, tid: str, ctx: Ctx) -> dict[str, Any]:
    with ctx.tx() as s:
        code = (_owned(s.get(Task, tid), pid, "Task").output_data or {}).get("code") or {}
    if not code.get("commit"):
        raise HTTPException(404, "This task has no committed code.")
    try:
        stat, text = worktree.diff(code["worktree"], code["base"], max_chars=300_000)
    except WorktreeError as e:
        raise HTTPException(409, f"The branch could not be read: {e}") from e
    return {"branch": code["branch"], "base": code["base"], "diffstat": stat, "diff": text}


@router.post("/projects/{pid}/tasks/{tid}/branch/remove")
def remove_branch(pid: str, tid: str, ctx: Ctx) -> dict[str, Any]:
    """Delete a coding task's worktree and branch, at the human's request. Unmerged work is lost."""
    with ctx.project_tx(pid) as (s, p):
        t = _owned(s.get(Task, tid), pid, "Task")
        wf = s.get(Workflow, t.workflow_id) if t.workflow_id else None
        if wf is not None and wf.status in ACTIVE_WF:
            raise HTTPException(409, f"The workflow is still {wf.status}. Cancel or finish it first.")
        data = dict(t.output_data or {})
        code = dict(data.get("code") or (t.input or {}).get("code") or {})
        if not code.get("branch") or not (p.repo_path or code.get("stage")):
            raise HTTPException(404, "This task has no branch.")
        try:
            if code.get("stage"):  # an in-place task's private copy; the owner's folder is untouched
                done = stage.remove(Path(code["worktree"]))
            else:
                done = worktree.remove(Path(p.repo_path), Path(code["worktree"]), code["branch"])
        except WorktreeError as e:
            raise HTTPException(409, str(e)) from e
        t.output_data = {**data, "code": {**code, "removed": True}}
        summary = f"Removed {', '.join(done) or 'nothing (already gone)'}"
        ctx.activity(s, pid, "human", "branch.removed", summary, workflow_id=t.workflow_id, task_id=t.id)
        ctx.emit(s, pid, "task.updated", {"id": t.id})
        return {"removed": done}


# ---- jobs (ADR 0008 step 4) -------------------------------------------------------------------
def _job_out(j: Job) -> dict[str, Any]:
    out = serialize.job(j)
    if j.status == "running":  # the live end of the log, read from the job's own folder
        out["log_tail"] = jobs.tail(Path(j.out_dir) / "output.log")
    return out


@router.get("/projects/{pid}/jobs")
def list_jobs(pid: str, ctx: Ctx, workflow_id: str | None = None) -> list[dict[str, Any]]:
    with ctx.project_tx(pid) as (s, _):
        stmt = select(Job).where(Job.project_id == pid)
        if workflow_id:
            stmt = stmt.where(Job.workflow_id == workflow_id)
        return [_job_out(j) for j in s.scalars(stmt.order_by(Job.created_at.desc()).limit(200))]


@router.get("/projects/{pid}/jobs/{jid}")
def get_job(pid: str, jid: str, ctx: Ctx) -> dict[str, Any]:
    with ctx.tx() as s:
        return _job_out(_owned(s.get(Job, jid), pid, "Job"))


@router.post("/projects/{pid}/jobs/{jid}/cancel")
async def cancel_job(pid: str, jid: str, ctx: Ctx) -> dict[str, Any]:
    _project(ctx, pid)
    ctx.engine.cancel_job(pid, jid)
    with ctx.tx() as s:
        return serialize.job(s.get(Job, jid))
