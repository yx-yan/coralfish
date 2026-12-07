"""Application context: one object that owns settings, the database, the event bus and the engine."""

from __future__ import annotations

import logging
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import DEFAULT_AGENTS, DEFAULT_TOOLS, DEMO_CONTEXT
from app.config import Settings
from app.db import Database
from app.events import EventBus
from app.gateway import AgentGateway
from app.memory import MemoryStore
from app.models import ActivityEvent, Agent, Project
from app.providers.base import ModelProvider
from app.providers.registry import ProviderRegistry
from app.services import canvas as canvas_service
from app.services import projects as folders
from app.services.repo import RepoView
from app.services.workspace import Workspace, WorkspaceError
from app.tools import REPO_READ_TOOLS, ToolExecutor, ToolPolicy

log = logging.getLogger("coralfish")

CANVAS_EVENTS = frozenset(
    {"workflow.updated", "task.updated", "approval.created", "approval.updated", "job.updated", "files.updated"}
)

DEFAULT_LIMITS: dict[str, Any] = {
    "max_iterations": 30,
    "max_tokens": 400_000,
    "max_cost_usd": 5.0,
    "timeout_s": 1800,
    "retry_limit": 2,
    "max_revisions": 3,
    "max_review_rounds": 2,
    "autopilot_rounds": 0,  # ADR 0012: automatic re-plans after a failed completion check; 0 = off
    "max_parallel_tasks": 3,
    "team_max": 6,
    "auto_staffing": False,
}

_INT_LIMITS = {
    "max_iterations",
    "max_tokens",
    "retry_limit",
    "max_revisions",
    "max_review_rounds",
    "autopilot_rounds",
    "max_parallel_tasks",
    "team_max",
}
_BOOL_LIMITS = {"auto_staffing"}


def normalize_limits(limits: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in limits.items():
        if k in _BOOL_LIMITS:
            if isinstance(v, bool):
                out[k] = v
            continue
        if k not in DEFAULT_LIMITS or isinstance(v, bool) or not isinstance(v, int | float):
            continue
        if v < 0 or (v == 0 and k not in ("retry_limit", "max_review_rounds", "autopilot_rounds")):
            continue
        out[k] = int(v) if k in _INT_LIMITS else float(v)
    return out


class AppContext:
    def __init__(
        self,
        settings: Settings,
        provider_overrides: dict[str, ModelProvider] | None = None,
        gateway: AgentGateway | None = None,
    ):
        from app.orchestration.engine import Engine

        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(settings.db_path)
        self.db.migrate(settings.db_path)
        self.bus = EventBus()
        self.providers = ProviderRegistry(settings, provider_overrides, gateway)
        self.gateway = self.providers.gateway
        self.memory = MemoryStore()
        self.policy = ToolPolicy()
        self.tools = ToolExecutor(self.policy)
        self._repos: dict[str, RepoView] = {}
        self._folders: dict[str, tuple[Path, Path | None, bool]] = {}
        self.engine = Engine(self)

    async def startup(self) -> None:
        self.seed_if_empty()
        await self.engine.recover()

    async def shutdown(self) -> None:
        await self.engine.shutdown()
        self.db.dispose()

    @contextmanager
    def tx(self) -> Iterator[Session]:
        events: list[tuple[str, str, dict[str, Any]]] = []
        with self.db.session() as s:
            s.info["events"] = events
            yield s
        for pid, type_, data in events:
            self.bus.publish(pid, type_, data)
        for pid in dict.fromkeys(pid for pid, type_, _ in events if type_ in CANVAS_EVENTS):
            self.sync_canvas(pid)

    @contextmanager
    def project_tx(self, project_id: str) -> Iterator[tuple[Session, Project]]:
        with self.tx() as s:
            p = s.get(Project, project_id)
            if p is None:
                raise WorkspaceError("Project not found.", 404)
            yield s, p

    def sync_canvas(self, project_id: str) -> None:
        try:
            if canvas_service.sync(self, project_id):
                self.bus.publish(project_id, "canvas.updated", {})
        except Exception:  # noqa: BLE001
            log.exception("canvas sync failed for project %s", project_id)

    @staticmethod
    def emit(s: Session, project_id: str, type_: str, data: dict[str, Any] | None = None) -> None:
        s.info.setdefault("events", []).append((project_id, type_, data or {}))

    def activity(
        self,
        s: Session,
        project_id: str,
        actor: str,
        type_: str,
        summary: str,
        *,
        workflow_id: str | None = None,
        task_id: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        s.add(
            ActivityEvent(
                project_id=project_id,
                actor=actor,
                type=type_,
                summary=summary,
                workflow_id=workflow_id,
                task_id=task_id,
                data=data or {},
            )
        )
        self.emit(s, project_id, "activity", {"type": type_})

    def project_folder(self, p: Project) -> Path:
        return Path(p.folder_path) if p.folder_path else (self.settings.data_dir / "workspaces" / p.id)

    def canvas_home(self, p: Project) -> Path:
        return folders.canvas_home(self.project_folder(p), p.placement)

    def folder_info(self, p: Project) -> dict[str, Any]:
        folder = self.project_folder(p)
        return {
            "path": str(folder),
            "display": folders.display_path(folder),
            "placement": p.placement,
            "slug": p.slug,
            "exists": folder.is_dir(),
        }

    def forget_folder(self, project_id: str) -> None:
        self._folders.pop(project_id, None)

    def workspace(self, project_id: str) -> Workspace:
        cached = self._folders.get(project_id)
        legacy = False
        if cached is None:
            with self.db.session() as s:
                p = s.get(Project, project_id)
                if p is None:
                    raise WorkspaceError("Project not found.", 404)
                repo = Path(p.repo_path) if p.placement == "repo" and p.repo_path else None
                cached = (self.project_folder(p), repo, p.placement == "folder")
                legacy = p.folder_path is None
            if not legacy:
                self._folders[project_id] = cached
        folder, repo, in_place = cached
        if legacy:
            ws = Workspace(folder)
            ws.ensure()
            return ws
        try:
            folders.check_existing(folder, repo_root=repo)
        except folders.ProjectFolderError as e:
            raise WorkspaceError(str(e), e.status) from e
        if not folder.is_dir():
            raise WorkspaceError(f"The project folder {folder} is missing. Locate it in the project settings.", 409)
        return Workspace(folder, in_place=in_place)

    def repo_for_path(self, path: str | Path) -> RepoView:
        key = str(path)
        view = self._repos.get(key)
        if view is None:
            view = self._repos[key] = RepoView(key)
        return view

    def repo(self, s: Session, project_id: str) -> RepoView | None:
        p = s.get(Project, project_id)
        return self.repo_for_path(p.repo_path) if p is not None and p.repo_path else None

    def create_project(
        self,
        s: Session,
        name: str,
        description: str = "",
        context: str = "",
        *,
        repo_root: Path | None = None,
        slug: str | None = None,
        open_folder: Path | None = None,
        mode: str | None = None,
    ) -> Project:
        mode = mode or self.settings.default_mode
        if mode == "live" and not self.settings.allow_paid_api:
            mode = "mock"
        if open_folder is not None:
            return self._open_project(s, name, description, context, open_folder, mode)
        parent = repo_root / "research" if repo_root is not None else self.settings.projects_dir
        slug = folders.check_slug(slug) if slug else folders.free_slug(parent, folders.slugify(name))
        target = folders.check_target(parent / slug, data_dir=self.settings.data_dir, repo_root=repo_root)
        p = Project(
            name=name,
            description=description,
            mode=mode,
            limits=dict(DEFAULT_LIMITS),
            slug=slug,
            placement="repo" if repo_root is not None else "own",
            folder_path=str(parent / slug if repo_root is not None else target),
            repo_path=str(repo_root) if repo_root is not None else None,
        )
        s.add(p)
        s.flush()
        existed = target.exists()
        try:
            folders.lay_out(target, project_id=p.id, name=name, description=description)
            for i, spec in enumerate(DEFAULT_AGENTS):
                s.add(Agent(project_id=p.id, position=i, tools=list(DEFAULT_TOOLS), **spec))
            if context:
                self.memory.add(
                    s,
                    p.id,
                    kind="project_context",
                    title="Project context",
                    content=context,
                    status="confirmed",
                    source="human",
                )
            s.flush()
        except Exception as e:
            if not existed:
                shutil.rmtree(target, ignore_errors=True)
            if isinstance(e, OSError):
                raise folders.ProjectFolderError(f"Could not create {target}: {e}", 500) from e
            raise
        self._folders[p.id] = (Path(p.folder_path), repo_root, False)
        self.activity(s, p.id, "system", "project.created", f"Project '{name}' created in {p.folder_path}")
        return p

    def _open_project(self, s: Session, name: str, description: str, context: str, folder: Path, mode: str) -> Project:
        """An in-place project (ADR 0011) on a folder the owner already has (validated by
        `folders.check_open_folder`). Agents write into the folder itself, as far as the repo.write
        ceiling allows; it starts delegated for the whole folder, and the owner narrows it in Settings."""
        marker = folders.read_marker(folder)
        if marker and marker.get("id") and s.get(Project, marker["id"]) is not None:
            raise folders.ProjectFolderError("This folder is already open as a Coralfish project.", 409)
        taken = s.scalar(select(Project.id).where(Project.folder_path == str(folder)).limit(1))
        if taken is not None:
            raise folders.ProjectFolderError("This folder is already open as a Coralfish project.", 409)
        p = Project(
            name=name,
            description=description,
            mode=mode,
            limits=dict(DEFAULT_LIMITS),
            slug=folders.slugify(folder.name),
            placement="folder",
            folder_path=str(folder),
            repo_path=str(folder) if (folder / ".git").is_dir() else None,
            permissions={"repo.write": {"level": "delegate", "scope": ["**"]}},
        )
        s.add(p)
        s.flush()
        try:
            folders.lay_out_in_place(folder, project_id=p.id, name=name)
        except OSError as e:
            raise folders.ProjectFolderError(f"Could not write {folder / folders.MARKER_DIR}: {e}", 500) from e
        tools = list(DEFAULT_TOOLS) + (list(REPO_READ_TOOLS) if p.repo_path else [])
        for i, spec in enumerate(DEFAULT_AGENTS):
            s.add(Agent(project_id=p.id, position=i, tools=list(tools), **spec))
        if context:
            self.memory.add(
                s,
                p.id,
                kind="project_context",
                title="Project context",
                content=context,
                status="confirmed",
                source="human",
            )
        s.flush()
        self._folders[p.id] = (folder, None, True)
        self.activity(s, p.id, "system", "project.created", f"Project '{name}' opened in place at {folder}")
        return p

    def seed_if_empty(self) -> None:
        with self.tx() as s:
            if s.scalar(select(Project.id).limit(1)) is None:
                p = self.create_project(
                    s,
                    "Demo: EV Aggregator RL",
                    "Synthetic demo project. All literature, outputs and results are simulated.",
                    DEMO_CONTEXT,
                )
                self.workspace(p.id).write_text(
                    "context/README.md",
                    "# Demo project context (synthetic)\n\n" + DEMO_CONTEXT + "\n",
                    overwrite=True,
                )
