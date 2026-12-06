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
from app.tools import ToolExecutor, ToolPolicy

log = logging.getLogger("coralfish")

# Events after which work may need a card on the canvas (ADR 0009 section 4).
CANVAS_EVENTS = frozenset(
    {"workflow.updated", "task.updated", "approval.created", "approval.updated", "job.updated", "files.updated"}
)

DEFAULT_LIMITS: dict[str, Any] = {
    "max_iterations": 30,  # model calls per workflow
    "max_tokens": 400_000,  # input + output, only enforced when the provider reports usage
    "max_cost_usd": 5.0,  # only enforced when cost can be estimated
    "timeout_s": 1800,  # active execution time, excluding time spent waiting for a human
    "retry_limit": 2,  # retries per model call for retryable errors
    "max_revisions": 3,  # re-plans after "request changes"
    "max_parallel_tasks": 3,  # independent tasks on different agents that run at the same time
    "team_max": 6,  # active agents, manager included; Manager proposals must fit (ADR 0010)
    "auto_staffing": False,  # create Manager proposals that pass every check without an approval
}

_INT_LIMITS = {"max_iterations", "max_tokens", "retry_limit", "max_revisions", "max_parallel_tasks", "team_max"}
_BOOL_LIMITS = {"auto_staffing"}


def normalize_limits(limits: dict[str, Any]) -> dict[str, Any]:
    """Keep known keys with positive values (retry_limit may be 0); integers stay integers; switches
    stay booleans."""
    out: dict[str, Any] = {}
    for k, v in limits.items():
        if k in _BOOL_LIMITS:
            if isinstance(v, bool):
                out[k] = v
            continue
        if k not in DEFAULT_LIMITS or isinstance(v, bool) or not isinstance(v, int | float):
            continue
        if v < 0 or (v == 0 and k != "retry_limit"):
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
        self._folders: dict[str, tuple[Path, Path | None]] = {}  # project id -> (folder, repo root or None)
        self.engine = Engine(self)

    # ---- lifecycle ---------------------------------------------------------------------------
    async def startup(self) -> None:
        self.seed_if_empty()
        await self.engine.recover()

    async def shutdown(self) -> None:
        await self.engine.shutdown()
        self.db.dispose()

    # ---- transactions with deferred events ---------------------------------------------------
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

    def sync_canvas(self, project_id: str) -> None:
        """Place cards for new work. A failure here never breaks the transaction that triggered it."""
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

    # ---- workspaces --------------------------------------------------------------------------
    def project_folder(self, p: Project) -> Path:
        """Where the project's files are: its folder (ADR 0009), or the old workspace."""
        if p.folder_path:
            return Path(p.folder_path)
        return self.settings.workspaces_dir / p.id

    def folder_info(self, p: Project) -> dict[str, Any]:
        folder = self.project_folder(p)
        return {
            "path": str(folder),
            "display": folders.display_path(folder),
            "placement": p.placement,
            "slug": p.slug,
            "legacy": p.folder_path is None,
            "exists": folder.is_dir(),
        }

    def forget_folder(self, project_id: str) -> None:
        self._folders.pop(project_id, None)

    def workspace(self, project_id: str) -> Workspace:
        cached = self._folders.get(project_id)
        if cached is None:
            with self.db.session() as s:
                p = s.get(Project, project_id)
                if p is None:
                    raise WorkspaceError("Project not found.", 404)
                repo = Path(p.repo_path) if p.placement == "repo" and p.repo_path else None
                cached = (self.project_folder(p), repo)
                legacy = p.folder_path is None
            if not legacy:
                self._folders[project_id] = cached
        else:
            legacy = False
        folder, repo = cached
        if legacy:
            ws = Workspace(folder)
            ws.ensure()  # old workspaces are created on demand, as before
            return ws
        try:
            folders.check_existing(folder, repo_root=repo)
        except folders.ProjectFolderError as e:
            raise WorkspaceError(str(e), e.status) from e
        if not folder.is_dir():
            # Never recreated silently (ADR 0009): the human may have moved or deleted it.
            raise WorkspaceError(f"The project folder {folder} is missing. Locate it in the project settings.", 409)
        folders.adopt_marker_dir(folder)
        return Workspace(folder)

    def repo(self, s: Session, project_id: str) -> RepoView | None:
        """The project's attached repository (read-only), or None."""
        p = s.get(Project, project_id)
        if p is None or not p.repo_path:
            return None
        view = self._repos.get(p.repo_path)
        if view is None:
            view = self._repos[p.repo_path] = RepoView(p.repo_path)
        return view

    # ---- projects ----------------------------------------------------------------------------
    def create_project(
        self,
        s: Session,
        name: str,
        description: str = "",
        context: str = "",
        *,
        repo_root: Path | None = None,
        slug: str | None = None,
    ) -> Project:
        """Create a project and its folder (ADR 0009): `<projects dir>/<slug>/`, or with `repo_root`
        (already validated by the caller) `<repo_root>/research/<slug>/`. A given slug must be free or
        name an empty folder; a derived one gets -2, -3… when taken."""
        mode = self.settings.default_mode
        if mode == "live" and not self.settings.allow_paid_api:
            mode = "mock"  # never start in a paid mode that is turned off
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
            # The transaction rolls back; do not leave a folder whose marker names no project.
            if not existed:
                shutil.rmtree(target, ignore_errors=True)
            if isinstance(e, OSError):
                raise folders.ProjectFolderError(f"Could not create {target}: {e}", 500) from e
            raise
        # Known before the transaction commits, so workspace() works inside it (e.g. the demo seed).
        self._folders[p.id] = (Path(p.folder_path), repo_root)
        self.activity(s, p.id, "system", "project.created", f"Project '{name}' created in {p.folder_path}")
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
                ws = self.workspace(p.id)
                ws.write_text(
                    "context/README.md",
                    "# Demo project context (synthetic)\n\n" + DEMO_CONTEXT + "\n",
                    overwrite=True,
                )
