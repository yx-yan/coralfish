"""Health, settings, projects, their folders and repository settings, and the dashboard."""

from __future__ import annotations

import asyncio
import shlex
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select

from app import permissions
from app.agents import CLI_CHOICES, DEFAULT_AGENTS, cli_models, effective_cli
from app.api.deps import (
    Ctx,
    _project,
    _project_out,
)
from app.memory import KINDS, STATUSES
from app.models import (
    Agent,
    Approval,
    ManualRequest,
    ModelCall,
    Project,
    Task,
    Workflow,
    iso,
)
from app.services import commands, jobs, serialize
from app.services import projects as folders
from app.services.context import DEFAULT_LIMITS, AppContext, normalize_limits
from app.services.jobs import experiment_limits
from app.services.repo import (
    RepoError,
    RepoView,
    validate_data_dirs,
    validate_python,
    validate_pythonpath,
    validate_repo_path,
    validate_test_commands,
)
from app.services.workspace import AppError
from app.tools import REPO_READ_TOOLS, TOOLS

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/settings")
def settings(ctx: Ctx) -> dict[str, Any]:
    return {
        "modes": [
            {"id": "subscription", "label": "Subscription", "available": True},
            {"id": "manual", "label": "Manual Chat", "available": True},
            {"id": "mock", "label": "Mock", "available": True},
            {"id": "local", "label": "Local Model (planned)", "available": False},
            {"id": "live", "label": "Paid API (optional)", "available": ctx.settings.allow_paid_api},
        ],
        "allow_paid_api": ctx.settings.allow_paid_api,
        "deployment": ctx.gateway.deployment,
        "cli_choices": list(CLI_CHOICES),
        "cli_models": cli_models(),
        "providers": ctx.providers.status(),
        "tools": [{"name": t.name, "description": t.description, "risk": t.risk} for t in TOOLS.values()],
        "capabilities": permissions.catalogue(),
        "jobs": dict(zip(("available", "reason"), jobs.available(), strict=True)),
        "shell_enabled": False,
        "default_limits": DEFAULT_LIMITS,
        "memory_kinds": KINDS,
        "memory_statuses": STATUSES,
        "projects_dir": folders.display_path(ctx.settings.projects_dir),
        "default_team": [{"name": a["name"], "role": a["role"]} for a in DEFAULT_AGENTS],
    }


# ---- projects ---------------------------------------------------------------------------------
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    context: str = Field(default="", max_length=20000)
    placement: Literal["own", "repo", "folder"] = "own"
    repo_path: str | None = Field(default=None, max_length=1000)
    slug: str | None = Field(default=None, max_length=60)
    # placement "folder" (ADR 0011): the existing folder to open and work in place.
    folder_path: str | None = Field(default=None, max_length=1000)
    # None: the configured default mode. Paid API mode is chosen in Settings, never at creation.
    mode: Literal["mock", "subscription", "manual"] | None = None


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    mode: Literal["mock", "subscription", "manual", "live", "local"] | None = None
    acknowledge_cloud: bool = False
    limits: dict[str, bool | float] | None = None
    repo_path: str | None = Field(default=None, max_length=1000)
    permissions: dict[str, Any] | None = None
    repo_python: str | None = Field(default=None, max_length=1000)
    repo_pythonpath: list[str] | None = Field(default=None, max_length=10)
    repo_test_commands: dict[str, str] | None = None
    repo_data_dirs: list[str] | None = Field(default=None, max_length=5)
    repo_experiment_commands: dict[str, str] | None = None
    repo_experiment_limits: dict[str, int] | None = None


@router.get("/projects")
def list_projects(ctx: Ctx) -> list[dict[str, Any]]:
    with ctx.tx() as s:
        return [_project_out(ctx, p) for p in s.scalars(select(Project).order_by(Project.created_at))]


@router.get("/projects/overview")
def projects_overview(ctx: Ctx) -> list[dict[str, Any]]:
    """One line per project for the Projects home, in a fixed number of queries."""
    with ctx.tx() as s:
        projects = list(s.scalars(select(Project).order_by(Project.created_at)))
        team: dict[str, list[dict[str, Any]]] = {}
        looks: dict[str, tuple[int, str]] = {}
        for a in s.scalars(select(Agent).where(Agent.archived_at.is_(None)).order_by(Agent.position)):
            looks[a.id] = (a.position, a.color)
            if a.enabled:
                team.setdefault(a.project_id, []).append(
                    {"id": a.id, "name": a.name, "position": a.position, "color": a.color, "status": a.status}
                )
        waiting: dict[str, list[str | None]] = {}
        for model in (Approval, ManualRequest):
            for pid, aid in s.execute(select(model.project_id, model.agent_id).where(model.status == "pending")):
                waiting.setdefault(pid, []).append(aid)
        newest = (
            select(Workflow.project_id, func.max(Workflow.created_at).label("at"))
            .group_by(Workflow.project_id)
            .subquery()
        )
        latest = {
            w.project_id: w
            for w in s.scalars(
                select(Workflow).join(
                    newest, (Workflow.project_id == newest.c.project_id) & (Workflow.created_at == newest.c.at)
                )
            )
        }
        out = []
        for p in projects:
            wait = waiting.get(p.id, [])
            first = next((a for a in wait if a in looks), None)
            wf = latest.get(p.id)
            folder = ctx.project_folder(p)
            out.append(
                {
                    "id": p.id,
                    "needs_you": len(wait),
                    "needs_agent_position": looks[first][0] if first else None,
                    "needs_agent_color": looks[first][1] if first else None,
                    "agents": team.get(p.id, []),
                    "workflow": None
                    if wf is None
                    else {
                        "status": wf.status,
                        "at": iso(wf.completed_at or wf.updated_at),
                        "has_report": bool(wf.report_path),
                    },
                    "canvas": folders.canvas_outline(ctx.canvas_home(p)) if folder.is_dir() else [],
                }
            )
    return out


@router.get("/projects/folder-preview")
def project_folder_preview(
    ctx: Ctx,
    name: str = Query(default="", max_length=120),
    placement: Literal["own", "repo", "folder"] = "own",
    repo_path: str = Query(default="", max_length=1000),
    slug: str = Query(default="", max_length=60),
    folder_path: str = Query(default="", max_length=1000),
) -> dict[str, Any]:
    try:
        if placement == "folder":
            if not folder_path.strip():
                return {"ok": False, "error": "Choose a folder."}
            target = folders.check_open_folder(folder_path, data_dir=ctx.settings.data_dir)
            return {
                "ok": True,
                "slug": None,
                "path": str(target),
                "display": folders.display_path(target),
                "git": (target / ".git").is_dir(),
            }
        if placement == "repo":
            if not repo_path.strip():
                return {"ok": False, "error": "Choose a repository."}
            repo_root: Path | None = validate_repo_path(repo_path)
            parent = repo_root / "research"
        else:
            repo_root, parent = None, ctx.settings.projects_dir
        chosen = folders.check_slug(slug) if slug else folders.free_slug(parent, folders.slugify(name or "project"))
        target = parent / chosen
        folders.check_target(target, data_dir=ctx.settings.data_dir, repo_root=repo_root)
    except AppError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "slug": chosen, "path": str(target), "display": folders.display_path(target)}


@router.post("/projects", status_code=201)
async def create_project(body: ProjectCreate, ctx: Ctx) -> dict[str, Any]:
    ready: list[str] = []
    if body.mode == "subscription":
        ready = [c for c in CLI_CHOICES if c != "manual" and (await ctx.gateway.usable(c))[0]]
        if not ready:
            raise HTTPException(
                400,
                "No subscription CLI is ready yet: install one, sign in and verify it (Get started on the "
                "Projects page), or start this project in Mock mode.",
            )
    return await asyncio.to_thread(_create_project, ctx, body, ready)


def _create_project(ctx: AppContext, body: ProjectCreate, ready: list[str]) -> dict[str, Any]:
    if body.placement == "folder":
        folder = folders.check_open_folder(body.folder_path or "", data_dir=ctx.settings.data_dir)
        with ctx.tx() as s:
            p = ctx.create_project(s, body.name, body.description, body.context, open_folder=folder, mode=body.mode)
            _staff_on_ready_clis(ctx, s, p, ready)
            return _project_out(ctx, p)
    repo_root = _validate_repo(ctx, body.repo_path or "") if body.placement == "repo" else None
    if body.placement == "repo" and repo_root is None:
        raise HTTPException(400, "Choose the repository the project lives in.")
    with ctx.tx() as s:
        p = ctx.create_project(
            s, body.name, body.description, body.context, repo_root=repo_root, slug=body.slug, mode=body.mode
        )
        if repo_root is not None:
            _apply_repo(ctx, s, p, repo_root)
        _staff_on_ready_clis(ctx, s, p, ready)
        return _project_out(ctx, p)


def _staff_on_ready_clis(ctx: AppContext, s: Any, p: Project, ready: list[str]) -> None:
    """A new Subscription project: agents of the default team whose CLI is not set up on this Mac move to
    the first one that is, so the first goal does not fall back to Manual Chat."""
    if not ready:
        return
    moved = []
    for a in s.scalars(select(Agent).where(Agent.project_id == p.id).order_by(Agent.position)):
        if effective_cli(a.cli, a.role) not in ready:
            a.cli, a.cli_model = ready[0], None
            moved.append(a.name)
    if moved:
        label = ctx.gateway.adapters[ready[0]].label
        ctx.activity(s, p.id, "system", "agents.cli", f"{', '.join(moved)} will run on {label}, the CLI set up here")


@router.get("/projects/{pid}")
def get_project(pid: str, ctx: Ctx) -> dict[str, Any]:
    return _project_out(ctx, _project(ctx, pid))


class FolderRelink(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


class Reveal(BaseModel):
    target: Literal["finder", "vscode"]


@router.post("/projects/{pid}/folder/relink")
def relink_project_folder(pid: str, body: FolderRelink, ctx: Ctx) -> dict[str, Any]:
    """Point a project at its folder after the human moved it (its marker must name this project)."""
    with ctx.project_tx(pid) as (s, p):
        if not p.folder_path:
            raise HTTPException(409, "This project has no folder of its own.")
        raw = Path(body.path.strip()).expanduser()
        if not raw.is_absolute() or "\x00" in body.path or not raw.is_dir():
            raise HTTPException(400, "Give the absolute path of the moved project folder.")
        marker = folders.read_marker(raw)
        if not marker or marker.get("id") != p.id:
            raise HTTPException(409, "That folder is not this project's folder (its .coralfish/project.json differs).")
        if p.placement == "repo":
            folders.check_existing(raw, repo_root=Path(p.repo_path or ""))
            folder = raw
        elif p.placement == "folder":
            folder = folders.check_open_folder(body.path, data_dir=ctx.settings.data_dir)
            p.repo_path = str(folder) if (folder / ".git").is_dir() else None  # the folder is its repository
        else:
            folder = raw.resolve()
            for forbidden in (folders.REPO_ROOT.resolve(), ctx.settings.data_dir.resolve()):
                if folder.is_relative_to(forbidden):
                    raise HTTPException(403, "A project folder cannot be inside the Coralfish folder or its data.")
        p.folder_path = str(folder)
        ctx.forget_folder(pid)
        ctx.activity(s, pid, "human", "project.folder", f"Project folder set to {folder}")
        ctx.emit(s, pid, "project.updated", {})
        return _project_out(ctx, p)


@router.post("/projects/{pid}/folder/reveal", status_code=204)
def reveal_project_folder(pid: str, body: Reveal, ctx: Ctx) -> Response:
    folders.reveal(ctx.project_folder(_project(ctx, pid)), body.target)
    return Response(status_code=204)


@router.patch("/projects/{pid}")
def patch_project(pid: str, body: ProjectPatch, ctx: Ctx) -> dict[str, Any]:
    with ctx.project_tx(pid) as (s, p):
        if body.name is not None:
            p.name = body.name
        if body.description is not None:
            p.description = body.description
        if (body.name is not None or body.description is not None) and p.folder_path:
            folders.sync_readme(Path(p.folder_path), p.name, p.description)
        if body.mode == "local":
            raise HTTPException(400, "Local Model Mode (Ollama) is planned and not available yet.")
        if body.mode == "live" and not ctx.settings.allow_paid_api:
            raise HTTPException(
                400,
                "Paid API mode is turned off. Coralfish never needs a paid API; set "
                "CORALFISH_ALLOW_PAID_API=true only if you want this optional extension.",
            )
        if body.mode == "live" and p.mode != "live":
            if not (body.acknowledge_cloud or p.live_acknowledged):
                raise HTTPException(
                    400,
                    "Live mode sends prompts and project content to cloud model providers. "
                    "Confirm with acknowledge_cloud=true.",
                )
            p.live_acknowledged = True
        if body.mode is not None:
            p.mode = body.mode
            ctx.activity(s, pid, "human", "project.mode", f"Model mode set to {body.mode}")
        if body.limits:
            p.limits = {**DEFAULT_LIMITS, **(p.limits or {}), **normalize_limits(body.limits)}
        if body.repo_path is not None:
            _attach_repo(ctx, s, p, body.repo_path)
        repo_fields = (
            body.repo_python,
            body.repo_pythonpath,
            body.repo_test_commands,
            body.repo_data_dirs,
            body.repo_experiment_commands,
            body.repo_experiment_limits,
        )
        if any(x is not None for x in repo_fields):
            _set_repo_settings(ctx, s, p, body)
        if body.permissions is not None:
            try:
                changed = permissions.validate_ceiling(body.permissions)
            except permissions.PermissionConfigError as e:
                raise HTTPException(400, str(e)) from e
            p.permissions = {**(p.permissions or {}), **changed}
            summary = ", ".join(f"{k}: {v['level']} {v['scope']}" for k, v in changed.items())
            ctx.activity(s, pid, "human", "permissions.updated", f"Permission ceiling changed: {summary}")
        ctx.emit(s, pid, "project.updated", {})
        return _project_out(ctx, p)


def _validate_repo(ctx: AppContext, raw: str) -> Path | None:
    if not raw.strip():
        return None
    root = validate_repo_path(raw)
    data = ctx.settings.data_dir.resolve()
    if root == data or root.is_relative_to(data):
        raise RepoError("The Coralfish data folder cannot be attached.")
    RepoView(root).files()  # git must be able to list it
    return root


def _attach_repo(ctx: AppContext, s: Any, p: Project, raw: str) -> None:
    if p.placement == "repo":
        raise HTTPException(400, "This project lives inside its repository; the repository cannot be changed.")
    if p.placement == "folder":
        raise HTTPException(400, "This project works in its own folder; that folder is its repository.")
    root = _validate_repo(ctx, raw)
    if root is None:
        if p.repo_path:
            ctx.activity(s, p.id, "human", "repo.detached", f"Detached repository {p.repo_path}")
        p.repo_path = None
        return
    _apply_repo(ctx, s, p, root)


def _apply_repo(ctx: AppContext, s: Any, p: Project, root: Path) -> None:
    p.repo_path = str(root)
    for a in s.scalars(select(Agent).where(Agent.project_id == p.id)):
        a.tools = list(dict.fromkeys([*(a.tools or []), *REPO_READ_TOOLS]))
    ctx.activity(s, p.id, "human", "repo.attached", f"Attached repository {root} (read-only)")


def _set_repo_settings(ctx: AppContext, s: Any, p: Project, body: ProjectPatch) -> None:
    rs = dict(p.repo_settings or {})
    try:
        if body.repo_python is not None:
            if body.repo_python.strip():
                rs.update(validate_python(body.repo_python))
            else:
                for k in ("python", "prefixes", "version"):
                    rs.pop(k, None)
        if (body.repo_pythonpath is not None or body.repo_test_commands is not None) and not p.repo_path:
            raise RepoError("Attach a repository first.")
        if body.repo_pythonpath is not None:
            rs["pythonpath"] = validate_pythonpath(body.repo_pythonpath, Path(p.repo_path))
        if body.repo_test_commands is not None:
            rs["test_commands"] = validate_test_commands(body.repo_test_commands)
        if body.repo_data_dirs is not None:
            forbidden = [ctx.settings.data_dir] + ([Path(p.repo_path)] if p.repo_path else [])
            rs["data_dirs"] = validate_data_dirs(body.repo_data_dirs, forbidden)
        if body.repo_experiment_commands is not None:
            rs["experiment_commands"] = commands.validate_all(body.repo_experiment_commands)
        if body.repo_experiment_limits is not None:
            rs["experiment_limits"] = experiment_limits(body.repo_experiment_limits)
    except (commands.CommandError, jobs.JobError) as e:
        raise HTTPException(getattr(e, "status", 400), str(e)) from e
    p.repo_settings = rs

    def listing(key: str) -> str:
        return ", ".join(f"{k}: {shlex.join(v)}" for k, v in (rs.get(key) or {}).items()) or "none"

    ctx.activity(
        s,
        p.id,
        "human",
        "repo.settings",
        f"Coding settings: python={rs.get('python')}, pythonpath={rs.get('pythonpath')}, "
        f"test commands: {listing('test_commands')}, data folders: {rs.get('data_dirs') or 'none'}, "
        f"experiments: {listing('experiment_commands')}, "
        f"experiment limits: {rs.get('experiment_limits') or 'defaults'}",
    )


@router.get("/projects/{pid}/dashboard")
def dashboard(pid: str, ctx: Ctx) -> dict[str, Any]:
    """Counts and sums computed by SQLite; only the ten newest workflows are loaded."""
    with ctx.project_tx(pid) as (s, _):
        wfs = list(
            s.scalars(select(Workflow).where(Workflow.project_id == pid).order_by(Workflow.created_at.desc()).limit(10))
        )
        reports = list(
            s.scalars(
                select(Workflow.report_path)
                .where(Workflow.project_id == pid, Workflow.report_path.is_not(None))
                .order_by(Workflow.created_at.desc())
            )
        )
        counts = dict(
            s.execute(select(Task.status, func.count()).where(Task.project_id == pid).group_by(Task.status)).all()
        )
        real_ok = (ModelCall.simulated.is_(False)) & ModelCall.ok.is_(True)

        def n(cond: Any) -> Any:
            return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

        row = s.execute(
            select(
                func.count(),
                n(ModelCall.simulated.is_(False)),
                n(ModelCall.ok.is_(False)),
                n(real_ok & ModelCall.tokens_in.is_(None)),
                n(real_ok & ModelCall.tokens_out.is_(None)),
                n(real_ok & ModelCall.cost_usd.is_(None)),
                func.coalesce(func.sum(case((real_ok, ModelCall.tokens_in))), 0),
                func.coalesce(func.sum(case((real_ok, ModelCall.tokens_out))), 0),
                func.coalesce(func.sum(case((real_ok, ModelCall.cost_usd))), 0.0),
            ).where(ModelCall.project_id == pid)
        ).one()
        total, real, failed, no_in, no_out, no_cost, tin, tout, cost = row
        by_provider: dict[str, dict[str, Any]] = {}
        for prov, billing, calls, bad, _ in s.execute(
            select(
                ModelCall.provider,
                ModelCall.billing,
                func.count(),
                n(ModelCall.ok.is_(False)),
                func.min(ModelCall.id).label("first"),
            )
            .where(ModelCall.project_id == pid)
            .group_by(ModelCall.provider, ModelCall.billing)
            .order_by("first")
        ):
            b = by_provider.setdefault(prov, {"provider": prov, "billing": billing, "calls": 0, "failed": 0})
            b["calls"] += calls
            b["failed"] += bad
        pending = s.scalar(
            select(func.count()).select_from(Approval).where(Approval.project_id == pid, Approval.status == "pending")
        )
        return {
            "current_goal": wfs[0].goal if wfs else None,
            "workflows": [serialize.workflow(w) for w in wfs],
            "task_counts": counts,
            "pending_approvals": pending,
            "reports": reports,
            "usage": {
                "calls": total,
                "simulated_calls": total - real,
                "failed_calls": failed,
                # None means unavailable: a provider did not report it, or every call was simulated.
                "tokens_in": tin if real and not no_in else None,
                "tokens_out": tout if real and not no_out else None,
                "cost_usd": cost if real and not no_cost else None,
                "by_provider": list(by_provider.values()),
            },
        }
