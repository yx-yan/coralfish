"""REST API and the per-project SSE stream. Every query is scoped by project id."""

from __future__ import annotations

import asyncio
import re
import shlex
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select

from app import permissions
from app.agents import CLI_CHOICES, DEFAULT_AGENTS, cli_models
from app.memory import KINDS, STATUSES
from app.models import (
    ActivityEvent,
    Agent,
    Approval,
    Job,
    ManualRequest,
    MemoryItem,
    Message,
    ModelCall,
    Project,
    Task,
    Workflow,
    iso,
    utcnow,
)
from app.services import canvas as canvas_service
from app.services import commands, export, jobs, serialize, stage, worklog, worktree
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
from app.services.workspace import TEXT_SUFFIXES, AppError, sanitize_filename
from app.services.worktree import WorktreeError
from app.tools import REPO_READ_TOOLS, TOOLS

router = APIRouter(prefix="/api")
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


# ---- health & settings ------------------------------------------------------------------------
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
def create_project(body: ProjectCreate, ctx: Ctx) -> dict[str, Any]:
    if body.placement == "folder":
        folder = folders.check_open_folder(body.folder_path or "", data_dir=ctx.settings.data_dir)
        with ctx.tx() as s:
            return _project_out(
                ctx, ctx.create_project(s, body.name, body.description, body.context, open_folder=folder)
            )
    repo_root = _validate_repo(ctx, body.repo_path or "") if body.placement == "repo" else None
    if body.placement == "repo" and repo_root is None:
        raise HTTPException(400, "Choose the repository the project lives in.")
    with ctx.tx() as s:
        p = ctx.create_project(s, body.name, body.description, body.context, repo_root=repo_root, slug=body.slug)
        if repo_root is not None:
            _apply_repo(ctx, s, p, repo_root)
        return _project_out(ctx, p)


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


# ---- messages & workflows ---------------------------------------------------------------------
class MessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    mode: Literal["chat", "goal"] = "chat"
    files: list[str] = Field(default_factory=list, max_length=5)
    thread: str = Field(default="team", min_length=1, max_length=40)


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
    return ctx.engine.post_message(pid, body.content, body.mode, body.files, body.thread)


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
    return {"path": ws.rel(target), "text": text, "truncated": truncated, "binary": False}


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


def install_error_handlers(app) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_, exc: AppError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)


# ---- Agent Gateway (subscription CLIs) ---------------------------------------------------------
@router.get("/gateway")
async def gateway_status(ctx: Ctx, refresh: bool = False) -> dict[str, Any]:
    return {
        "deployment": ctx.gateway.deployment,
        "adapters": await ctx.gateway.status(force=refresh),
        "sessions": ctx.gateway.session_view(),
    }


@router.post("/gateway/{adapter_id}/probe")
async def gateway_probe(adapter_id: GatewayId, ctx: Ctx) -> dict[str, Any]:
    """Runs ONE real minimal call through the vendor CLI (uses a little of the plan). Human-initiated."""
    result = await ctx.gateway.probe(adapter_id)
    return {"result": result, "adapters": await ctx.gateway.status()}


class ExtraUsageBody(BaseModel):
    acknowledged: bool


@router.post("/gateway/{adapter_id}/extra-usage")
async def gateway_extra_usage(adapter_id: GatewayId, body: ExtraUsageBody, ctx: Ctx) -> dict[str, Any]:
    ctx.gateway.acknowledge_extra_usage(adapter_id, body.acknowledged)
    return {"adapters": await ctx.gateway.status()}
