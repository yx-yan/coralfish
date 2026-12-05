"""Application context: one object that owns settings, the database, the event bus and the engine."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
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
from app.services.repo import RepoView
from app.services.workspace import Workspace
from app.tools import ToolExecutor, ToolPolicy

log = logging.getLogger("researchos")

DEFAULT_LIMITS: dict[str, Any] = {
    "max_iterations": 30,  # model calls per workflow
    "max_tokens": 400_000,  # input + output, only enforced when the provider reports usage
    "max_cost_usd": 5.0,  # only enforced when cost can be estimated
    "timeout_s": 1800,  # active execution time, excluding time spent waiting for a human
    "retry_limit": 2,  # retries per model call for retryable errors
    "max_revisions": 3,  # re-plans after "request changes"
    "max_parallel_tasks": 3,  # independent tasks on different agents that run at the same time
}

_INT_LIMITS = {"max_iterations", "max_tokens", "retry_limit", "max_revisions", "max_parallel_tasks"}


def normalize_limits(limits: dict[str, Any]) -> dict[str, Any]:
    """Keep known keys with positive values (retry_limit may be 0); integers stay integers."""
    out: dict[str, Any] = {}
    for k, v in limits.items():
        if k not in DEFAULT_LIMITS or not isinstance(v, int | float):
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
    def workspace(self, project_id: str) -> Workspace:
        ws = Workspace(self.settings.workspaces_dir / project_id)
        ws.ensure()
        return ws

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
    def create_project(self, s: Session, name: str, description: str = "", context: str = "") -> Project:
        mode = self.settings.default_mode
        if mode == "live" and not self.settings.allow_paid_api:
            mode = "mock"  # never start in a paid mode that is turned off
        p = Project(name=name, description=description, mode=mode, limits=dict(DEFAULT_LIMITS))
        s.add(p)
        s.flush()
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
        self.workspace(p.id)
        self.activity(s, p.id, "system", "project.created", f"Project '{name}' created")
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
