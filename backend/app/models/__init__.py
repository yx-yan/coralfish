"""ORM models. SQLite is the single source of truth: every task, approval and message is a row."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utcnow() -> datetime:
    """Naive UTC. SQLite has no time zones, so everything stored is UTC by convention."""
    return datetime.now(UTC).replace(tzinfo=None)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") + "Z" if dt else None


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Project(Timestamped, Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("prj"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    # mock: simulated provider. subscription: each agent's official CLI under the user's own login.
    # manual: the human relays prompts through the vendors' web apps. live: paid API (optional, off by
    # default). local: planned (Ollama).
    mode: Mapped[str] = mapped_column(String(20), default="mock")
    live_acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    limits: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Absolute path of a local git repository attached read-only (ADR 0008). None: no repository.
    repo_path: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    # Permission ceiling set by the human (ADR 0008): {capability: {"level", "scope"}}. Empty: defaults.
    # Nullable so the forward migration can add it to existing databases; None means the defaults.
    permissions: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=dict)
    # How coding tasks run code from the repository (ADR 0008 step 3), set by the human:
    # {"python": abs path, "prefixes": [sys.prefix, sys.base_prefix], "pythonpath": [repo-relative]}.
    repo_settings: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=dict)
    # Where the project's files live (ADR 0009). placement "own": <projects dir>/<slug>; "repo":
    # <repo_path>/research/<slug>; "folder" (ADR 0011): an existing folder worked on in place.
    # folder_path None: a project from before ADR 0009 whose files are still in
    # <data dir>/workspaces/<id> (it keeps working there until the human moves it).
    slug: Mapped[str | None] = mapped_column(String(60), nullable=True, default=None)
    placement: Mapped[str] = mapped_column(String(10), default="own", server_default="own")
    folder_path: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)


class Agent(Timestamped, Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("agt"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    handle: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(80))
    # Orchestration role: manager | researcher | reviewer | custom. Independent of the provider.
    role: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    # Subscription Mode: claude_code | codex_cli | gemini_cli | manual (None = default for the role).
    cli: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Model alias passed to the CLI (e.g. "sonnet"); None = the CLI's own default.
    cli_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Paid API mode only.
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    tools: Mapped[list[str]] = mapped_column(JSON, default=list)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=4000)
    # low | high | max, or None for the provider default. Sent to OpenAI-format providers.
    reasoning_effort: Mapped[str | None] = mapped_column(String(10), nullable=True)
    color: Mapped[str] = mapped_column(String(20), default="slate")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="idle")
    # Set when the human removes an agent that has history: it is kept (and disabled) for the record,
    # hidden from the team. An agent without history is deleted instead.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # ADR 0010: an agent the Manager proposed and the human approved belongs to the workflow that
    # created it and is archived when that workflow ends, unless the human keeps it (kept_at).
    temporary: Mapped[bool] = mapped_column(Boolean, default=False)
    workflow_id: Mapped[str | None] = mapped_column(String, nullable=True)
    kept_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Workflow(Timestamped, Base):
    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("wf"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    goal: Mapped[str] = mapped_column(Text)
    input_files: Mapped[list[str]] = mapped_column(JSON, default=list)
    # running | waiting_approval | paused | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="running")
    # planning | executing | reviewing | synthesizing | awaiting_decision | reporting | done | closed
    phase: Mapped[str] = mapped_column(String(20), default="planning")
    revision: Mapped[int] = mapped_column(Integer, default=0)
    # Automatic rework rounds within this revision: reviewers asked for changes and the tasks were
    # redone without the human (limited by limits["max_review_rounds"]).
    review_round: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Autopilot (ADR 0012): what "done" means for this goal, checked after each review, and how many
    # times the workflow re-planned by itself because the check failed (limits["autopilot_rounds"]).
    done_when: Mapped[str | None] = mapped_column(Text, nullable=True)
    autopilot_round: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    limits: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    tokens_known: Mapped[bool] = mapped_column(Boolean, default=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    cost_known: Mapped[bool] = mapped_column(Boolean, default=True)
    active_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_path: Mapped[str | None] = mapped_column(String, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Task(Timestamped, Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("tsk"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str | None] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(20))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    assignee_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # backlog | pending | in_progress | waiting_approval | blocked | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="backlog")
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    depends_on: Mapped[list[str]] = mapped_column(JSON, default=list)
    acceptance_criteria: Mapped[list[str]] = mapped_column(JSON, default=list)
    input: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Permissions for this task (ADR 0008): [{"capability", "scope", "status", "source", ...}].
    # None: planned before grants existed, which means the project's default grants.
    grants: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True, default=None)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Approval(Timestamped, Base):
    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_project_status", "project_id", "status"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("apr"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str | None] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # decision: a research decision proposed by the manager; tool: a gated tool call.
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    proposed_action: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    alternatives: Mapped[list[str]] = mapped_column(JSON, default=list)
    expected_outcome: Mapped[str] = mapped_column(Text, default="")
    risk: Mapped[str] = mapped_column(Text, default="")
    risk_level: Mapped[str] = mapped_column(String(10), default="medium")
    estimated_cost: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # pending | approved | rejected | changes_requested | cancelled
    status: Mapped[str] = mapped_column(String(20), default="pending")
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_project_thread_created", "project_id", "thread", "created_at"),
        Index("ix_messages_project_agent_status_created", "project_id", "agent_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("msg"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflows.id", ondelete="CASCADE"), nullable=True, index=True
    )
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True)
    author_type: Mapped[str] = mapped_column(String(10))  # user | agent | system
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # chat | goal | plan | task_output | review | proposal | report | event
    kind: Mapped[str] = mapped_column(String(20), default="chat")
    content: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="complete")  # streaming | complete | error | stopped
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    # "team" (the group conversation and every workflow message) or an agent id: a direct
    # conversation with that agent (docs/redesign-v2.md 6.5).
    thread: Mapped[str] = mapped_column(String(40), default="team", server_default="team")


class MemoryItem(Timestamped, Base):
    __tablename__ = "memory_items"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("mem"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    # project_context | finding | decision | task_result | open_question | lesson
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    # confirmed (by a human) | agent_inferred | unverified
    status: Mapped[str] = mapped_column(String(20), default="unverified")
    source: Mapped[str] = mapped_column(String(80), default="human")
    workflow_id: Mapped[str | None] = mapped_column(String, nullable=True)
    task_id: Mapped[str | None] = mapped_column(String, nullable=True)


class ActivityEvent(Base):
    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(80))
    type: Mapped[str] = mapped_column(String(40))
    summary: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ModelCall(Base):
    __tablename__ = "model_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String, nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(30))
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    # simulated | subscription | manual | api. Subscription and manual calls cost nothing extra.
    billing: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Vendor CLI session id, when the CLI reported one.
    session_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ManualRequest(Timestamped, Base):
    """A prompt the human copies into a vendor's web app, and the reply they import back.

    pending -> answered (reply imported) -> consumed (the engine parsed it and moved on)
    answered -> invalid (reply had no valid JSON block; a new pending request replaces it)
    pending -> cancelled (workflow cancelled)
    """

    __tablename__ = "manual_requests"
    __table_args__ = (Index("ix_manual_requests_project_status", "project_id", "status"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("man"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflows.id", ondelete="CASCADE"), nullable=True, index=True
    )
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    purpose: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(20), default="chat")  # message kind of the eventual reply
    target: Mapped[str] = mapped_column(String(80), default="")  # suggested web app
    reason: Mapped[str] = mapped_column(Text, default="")  # why this call is manual
    prompt: Mapped[str] = mapped_column(Text)  # complete text to copy
    context: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # chat continuation
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_id: Mapped[str | None] = mapped_column(String, nullable=True)


class Job(Timestamped, Base):
    """A command from the human's allowlist, run in the job sandbox (ADR 0008 step 4).

    awaiting_approval -> queued -> running -> succeeded | failed | timeout | memory | cancelled | error
    awaiting_approval -> rejected; queued -> cancelled; running -> interrupted (server restart).
    A job is never restarted silently: `interrupted` is final.
    """

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("job"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str | None] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), default="experiment")
    round: Mapped[int] = mapped_column(Integer, default=1)
    command: Mapped[str] = mapped_column(String(40))
    args: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    argv: Mapped[list[str]] = mapped_column(JSON, default=list)  # resolved, without the sandbox wrapper
    reason: Mapped[str] = mapped_column(Text, default="")
    cwd: Mapped[str] = mapped_column(Text)
    branch: Mapped[str | None] = mapped_column(String(200), nullable=True)
    out_dir: Mapped[str] = mapped_column(Text)
    limits: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    approval_id: Mapped[str | None] = mapped_column(String, nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_mem_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    log_tail: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


JOB_FINAL = ("succeeded", "failed", "timeout", "memory", "cancelled", "error", "rejected", "interrupted")
