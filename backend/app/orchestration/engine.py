"""Workflow engine: an explicit state machine persisted in SQLite.

    planning -> executing -> reviewing -> synthesizing -> awaiting_decision -> reporting -> done
                   |                                           |
                   +-- tool call needs approval (pause)        +-- approve / reject / request changes

Any step can also stop in `waiting_input` (Manual Chat: a prompt waits for the human to relay it
through a vendor's web app and import the reply) or `paused` (the Agent Gateway blocked a call:
plan limit reached, extra usage, sign-in). Both resume from the saved state.

Each step reads its state from the database, does one unit of work and writes the result back
before the next step starts, so a restart resumes at the last completed step. Waiting for a human is
a database state (`waiting_approval`), not a coroutine that has to survive a restart. Approvals are
enforced here and in `ToolExecutor`, never by prompt text.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import effective_cli
from app.models import Agent, Approval, ManualRequest, Message, ModelCall, Project, Task, Workflow, utcnow
from app.orchestration import prompts
from app.providers.base import ChatTurn, GatewayBlocked, ModelRequest, ProviderError, StreamEvent
from app.providers.registry import Route
from app.services import serialize
from app.services.context import DEFAULT_LIMITS
from app.services.workspace import WorkspaceError
from app.tools import ToolDenied

if TYPE_CHECKING:
    from app.services.context import AppContext

log = logging.getLogger("researchos.engine")

OPEN_TASK = ("backlog", "pending", "in_progress", "waiting_approval", "blocked")
_MENTION = re.compile(r"@([A-Za-z0-9_-]{2,40})")


class EngineError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Interrupted(Exception):
    """The human paused or cancelled the workflow while a step was running."""


class BudgetExceeded(Exception):
    pass


class AgentCallFailed(Exception):
    pass


class ManualReplyRequired(Exception):
    """Manual Chat: the call waits for the human to relay the prompt and import the reply."""

    def __init__(self, request_id: str):
        super().__init__(request_id)
        self.request_id = request_id


class WorkflowBlocked(Exception):
    """The Agent Gateway refused or stopped a call (quota, extra billing, sign-in). Pause, do not fail."""


class Engine:
    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self._runs: dict[str, asyncio.Task[None]] = {}
        self._restart: set[str] = set()
        self._stop: set[str] = set()
        self._run_started: dict[str, float] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self._handlers: dict[str, Callable[[str], Awaitable[bool]]] = {
            "planning": self._plan,
            "executing": self._execute,
            "reviewing": self._review,
            "synthesizing": self._synthesize,
            "reporting": self._report,
        }

    # =========================================================================================
    # Runner management
    # =========================================================================================
    def start(self, wf_id: str) -> None:
        current = self._runs.get(wf_id)
        if current is not None and not current.done():
            # A previous run is still unwinding (e.g. pause then quick resume): start again after it.
            self._restart.add(wf_id)
            return
        self._stop.discard(wf_id)
        self._runs[wf_id] = asyncio.create_task(self._run(wf_id), name=f"workflow-{wf_id}")

    def spawn(self, coro: Coroutine[Any, Any, Any]) -> None:
        t = asyncio.create_task(coro)
        self._background.add(t)
        t.add_done_callback(self._background.discard)

    async def idle(self, timeout: float = 30.0) -> None:
        """Wait until no workflow or chat task is running. Used by tests and graceful shutdown."""
        deadline = time.monotonic() + timeout
        while True:
            pending = [t for t in [*self._runs.values(), *self._background] if not t.done()]
            if not pending:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Engine did not become idle in time.")
            await asyncio.wait(pending, timeout=remaining)

    async def recover(self) -> None:
        """After a restart: repair half-finished rows and resume workflows that were running."""
        running: list[str] = []
        with self.ctx.tx() as s:
            for m in s.scalars(select(Message).where(Message.status == "streaming")):
                m.status = "error"
                m.content = (m.content + "\n\n" if m.content else "") + "*Interrupted by a server restart.*"
            for a in s.scalars(select(Agent).where(Agent.status != "idle")):
                a.status = "idle"
            for wf in s.scalars(select(Workflow).where(Workflow.status == "running")):
                self._reset_unfinished_tasks(s, wf.id)
                running.append(wf.id)
                self.ctx.activity(
                    s,
                    wf.project_id,
                    "system",
                    "workflow.recovered",
                    "Workflow resumed after restart",
                    workflow_id=wf.id,
                )
        for wf_id in running:
            self.start(wf_id)

    async def shutdown(self) -> None:
        tasks = [t for t in [*self._runs.values(), *self._background] if not t.done()]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, wf_id: str) -> None:
        self._run_started[wf_id] = time.monotonic()
        try:
            while True:
                with self.ctx.tx() as s:
                    wf = s.get(Workflow, wf_id)
                    if wf is None or wf.status != "running":
                        return
                    phase = wf.phase
                handler = self._handlers.get(phase)
                if handler is None:
                    self._fail(wf_id, f"Workflow is in an unknown phase '{phase}'.")
                    return
                if not await handler(wf_id):
                    return
        except Interrupted:
            with self.ctx.tx() as s:
                self._reset_unfinished_tasks(s, wf_id)
        except BudgetExceeded as e:
            self._pause_for_limit(wf_id, str(e))
        except ManualReplyRequired as e:
            self._wait_for_manual(wf_id, e.request_id)
        except WorkflowBlocked as e:
            self._pause_for_limit(
                wf_id,
                str(e),
                hint="All state is saved. Resume when this is resolved, or switch the project to Manual Chat mode.",
            )
        except AgentCallFailed as e:
            self._fail(wf_id, str(e))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - a bug must fail the workflow, not kill the server
            log.exception("workflow %s crashed", wf_id)
            self._fail(wf_id, f"Internal error: {type(e).__name__}")
        finally:
            started = self._run_started.pop(wf_id, None)
            self._stop.discard(wf_id)
            if started is not None:
                try:
                    with self.ctx.tx() as s:
                        wf = s.get(Workflow, wf_id)
                        if wf is not None:
                            wf.active_seconds += time.monotonic() - started
                except Exception:  # noqa: BLE001 - database may already be closed on shutdown
                    pass
            if wf_id in self._restart:
                self._restart.discard(wf_id)
                asyncio.get_running_loop().call_soon(self.start, wf_id)

    # =========================================================================================
    # Public operations (called by the API)
    # =========================================================================================
    def post_message(
        self, project_id: str, content: str, mode: str = "chat", files: list[str] | None = None
    ) -> dict[str, Any]:
        content = content.strip()
        if not content:
            raise EngineError("Message is empty.")
        files = files or []
        ws = self.ctx.workspace(project_id)
        for f in files:
            if not ws.resolve(f).is_file():
                raise EngineError(f"Referenced file '{f}' does not exist.", 404)
        with self.ctx.tx() as s:
            msg = Message(
                project_id=project_id,
                author_type="user",
                kind="goal" if mode == "goal" else "chat",
                content=content,
                data={"files": files} if files else {},
            )
            s.add(msg)
            s.flush()
            self.ctx.emit(s, project_id, "message.created", serialize.message(msg))
            result: dict[str, Any] = {"message": serialize.message(msg)}
            if mode == "goal":
                project = s.get(Project, project_id)
                wf = Workflow(
                    project_id=project_id,
                    goal=content,
                    input_files=files,
                    limits={**DEFAULT_LIMITS, **(project.limits or {})},
                )
                s.add(wf)
                s.flush()
                msg.workflow_id = wf.id
                self._system_message(s, project_id, f"Workflow started for goal: {content}", wf.id)
                self.ctx.activity(s, project_id, "human", "workflow.created", "New goal submitted", workflow_id=wf.id)
                self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
                result["workflow"] = serialize.workflow(wf)
        if mode == "goal":
            self.start(result["workflow"]["id"])
        else:
            self.spawn(self._chat_reply(project_id, content))
        return result

    def pause(self, project_id: str, wf_id: str) -> None:
        with self.ctx.tx() as s:
            wf = self._get_wf(s, project_id, wf_id)
            if wf.status != "running":
                raise EngineError(f"Only a running workflow can be paused (status: {wf.status}).", 409)
            wf.status = "paused"
            wf.error = "Paused by the human."
            self._system_message(s, project_id, "Workflow paused by the human.", wf.id)
            self.ctx.activity(s, project_id, "human", "workflow.paused", "Workflow paused", workflow_id=wf.id)
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
        self._stop.add(wf_id)

    def resume(self, project_id: str, wf_id: str) -> None:
        with self.ctx.tx() as s:
            wf = self._get_wf(s, project_id, wf_id)
            if wf.status not in ("paused", "waiting_input"):
                raise EngineError(f"Only a paused workflow can be resumed (status: {wf.status}).", 409)
            if wf.status == "waiting_input":
                # E.g. after switching from Manual Chat to Subscription mode: drop the unanswered prompt.
                self._cancel_manual(s, wf.id)
            wf.status = "running"
            wf.error = None
            self.ctx.activity(s, project_id, "human", "workflow.resumed", "Workflow resumed", workflow_id=wf.id)
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
        self.start(wf_id)

    def cancel(self, project_id: str, wf_id: str) -> None:
        with self.ctx.tx() as s:
            wf = self._get_wf(s, project_id, wf_id)
            if wf.status in ("completed", "cancelled"):
                raise EngineError(f"Workflow is already {wf.status}.", 409)
            wf.status = "cancelled"
            wf.phase = "closed"
            for t in s.scalars(select(Task).where(Task.workflow_id == wf.id, Task.status.in_(OPEN_TASK))):
                t.status = "cancelled"
                self.ctx.emit(s, project_id, "task.updated", {"id": t.id})
            for a in s.scalars(select(Approval).where(Approval.workflow_id == wf.id, Approval.status == "pending")):
                a.status = "cancelled"
                a.decided_at = utcnow()
                self.ctx.emit(s, project_id, "approval.updated", {"id": a.id})
            self._cancel_manual(s, wf.id)
            self._system_message(s, project_id, "Workflow cancelled by the human. Nothing further will run.", wf.id)
            self.ctx.activity(s, project_id, "human", "workflow.cancelled", "Workflow cancelled", workflow_id=wf.id)
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
        self._stop.add(wf_id)

    def retry(self, project_id: str, wf_id: str) -> None:
        with self.ctx.tx() as s:
            wf = self._get_wf(s, project_id, wf_id)
            if wf.status != "failed":
                raise EngineError("Only a failed workflow can be retried.", 409)
            for t in s.scalars(select(Task).where(Task.workflow_id == wf.id, Task.status == "failed")):
                t.status = "pending"
                t.error = None
                self.ctx.emit(s, project_id, "task.updated", {"id": t.id})
            wf.status = "running"
            wf.error = None
            self.ctx.activity(s, project_id, "human", "workflow.retried", "Workflow retried", workflow_id=wf.id)
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
        self.start(wf_id)

    def update_limits(self, project_id: str, wf_id: str, limits: dict[str, Any]) -> None:
        with self.ctx.tx() as s:
            wf = self._get_wf(s, project_id, wf_id)
            wf.limits = {**wf.limits, **{k: v for k, v in limits.items() if k in DEFAULT_LIMITS}}
            self.ctx.activity(
                s, project_id, "human", "workflow.limits", "Workflow limits changed", workflow_id=wf.id, data=limits
            )
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})

    def decide(self, project_id: str, approval_id: str, decision: str, note: str = "") -> dict[str, Any]:
        if decision not in ("approve", "reject", "request_changes"):
            raise EngineError("Decision must be approve, reject or request_changes.")
        note = (note or "").strip()
        if decision == "request_changes" and not note:
            raise EngineError("Describe the changes you want.")
        start = False
        with self.ctx.tx() as s:
            a = s.get(Approval, approval_id)
            if a is None or a.project_id != project_id:
                raise EngineError("Approval not found.", 404)
            if a.status != "pending":
                raise EngineError(f"This request was already resolved ({a.status}).", 409)
            wf = s.get(Workflow, a.workflow_id)
            a.status = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}[decision]
            a.decision_note = note or None
            a.decided_at = utcnow()
            label = {"approve": "approved", "reject": "rejected", "request_changes": "requested changes to"}
            self.ctx.activity(
                s,
                project_id,
                "human",
                f"approval.{a.status}",
                f"Human {label[decision]} '{a.title}'",
                workflow_id=a.workflow_id,
                task_id=a.task_id,
                data={"note": note} if note else {},
            )
            if a.kind == "tool":
                self._decide_tool(s, a, decision, note)
            else:
                self._decide_direction(s, a, wf, decision, note)
            if wf.status == "waiting_approval":
                wf.status = "running"
                start = True
            self.ctx.emit(s, project_id, "approval.updated", {"id": a.id})
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
            out = serialize.approval(a)
            wf_id = wf.id
        if start:
            self.start(wf_id)
        return out

    def _decide_tool(self, s: Session, a: Approval, decision: str, note: str) -> None:
        task = s.get(Task, a.task_id)
        agent = s.get(Agent, task.assignee_id) if task.assignee_id else None
        data = copy.deepcopy(task.output_data or {})
        calls = data.get("tool_calls", [])
        idx = a.payload.get("call_index")
        if not isinstance(idx, int) or idx >= len(calls):
            raise EngineError("The approved tool call no longer exists.", 409)
        call = calls[idx]
        if call.get("tool") != a.payload.get("tool") or call.get("args") != a.payload.get("args"):
            raise EngineError("The tool call changed after the approval was requested.", 409)
        if decision == "approve":
            ws = self.ctx.workspace(a.project_id)
            try:
                call["result"] = self.ctx.tools.execute(
                    call["tool"], call["args"], agent.tools if agent else [], ws, approved=True
                )
                call["state"] = "executed"
                self.ctx.activity(
                    s,
                    a.project_id,
                    "system",
                    "tool.executed",
                    f"{call['tool']} executed after approval: {call['result']}",
                    workflow_id=a.workflow_id,
                    task_id=task.id,
                )
                self.ctx.emit(s, a.project_id, "files.updated", {})
            except (ToolDenied, WorkspaceError) as e:
                call["state"] = "failed"
                call["error"] = str(e)
            task.status = "in_progress"
        elif decision == "reject":
            call["state"] = "rejected"
            self.ctx.activity(
                s,
                a.project_id,
                "system",
                "tool.rejected",
                f"{call['tool']} was not executed (rejected by human)",
                workflow_id=a.workflow_id,
                task_id=task.id,
            )
            task.status = "in_progress"
        else:
            data = {}
            task.output = None
            task.feedback = note
            task.status = "pending"
        task.output_data = data
        self.ctx.emit(s, a.project_id, "task.updated", {"id": task.id})

    def _decide_direction(self, s: Session, a: Approval, wf: Workflow, decision: str, note: str) -> None:
        ws = self.ctx.workspace(a.project_id)
        stamp = utcnow().strftime("%Y-%m-%d")
        record = (
            f"# Decision: {a.title}\n\n- Status: **{a.status}**\n- Decided: {utcnow().isoformat()}Z\n"
            f"- Workflow: {wf.id} (revision {wf.revision})\n\n## Proposed action\n\n{a.proposed_action}\n\n"
            f"## Reason\n\n{a.reason}\n\n## Alternatives\n\n"
            + "\n".join(f"- {x}" for x in a.alternatives)
            + f"\n\n## Risk ({a.risk_level})\n\n{a.risk}\n\n## Human note\n\n{note or '(none)'}\n"
        )
        try:
            ws.write_text(f"decisions/{stamp}-{a.id}.md", record)
            self.ctx.emit(s, a.project_id, "files.updated", {})
        except WorkspaceError:
            log.warning("could not write decision record for %s", a.id)

        if decision == "approve":
            wf.phase = "reporting"
            wf.decision_summary = a.proposed_action
            self.ctx.memory.add(
                s,
                a.project_id,
                kind="decision",
                title=a.title,
                content=a.proposed_action,
                status="confirmed",
                source="human",
                workflow_id=wf.id,
            )
        elif decision == "reject":
            wf.status = "cancelled"
            wf.phase = "closed"
            wf.error = "The human rejected the proposal."
            self.ctx.memory.add(
                s,
                a.project_id,
                kind="decision",
                title=f"Rejected: {a.title}",
                content=f"{a.proposed_action}\n\nNote: {note or '(none)'}",
                status="confirmed",
                source="human",
                workflow_id=wf.id,
            )
            self._system_message(
                s, a.project_id, "Proposal rejected. The workflow is closed and nothing further was executed.", wf.id
            )
        else:
            wf.revision += 1
            wf.feedback = note
            wf.phase = "planning"
            self.ctx.memory.add(
                s,
                a.project_id,
                kind="lesson",
                title=f"Changes requested: {a.title}",
                content=note,
                status="confirmed",
                source="human",
                workflow_id=wf.id,
            )
            self._system_message(
                s, a.project_id, f"Changes requested. Re-planning as revision {wf.revision}: {note}", wf.id
            )
        self.ctx.emit(s, a.project_id, "memory.updated", {})

    # =========================================================================================
    # Phase handlers. Each returns True to continue, False to stop the runner.
    # =========================================================================================
    async def _plan(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            if wf.revision > int(wf.limits.get("max_revisions", 3)):
                raise BudgetExceeded(f"Reached the maximum of {wf.limits.get('max_revisions')} re-plans.")
            manager = self._manager(s, wf.project_id)
            project_id, goal, revision, feedback = wf.project_id, wf.goal, wf.revision, wf.feedback
            memory = self.ctx.memory.context_for(s, project_id, goal)
            previous = ""
            if revision:
                prev = s.scalars(select(Task).where(Task.workflow_id == wf_id, Task.revision == revision - 1))
                previous = "\n".join(f"- {t.key} {t.title}: {(t.output_data or {}).get('summary', '')}" for t in prev)
            files = self._files_context(project_id, wf.input_files)
        prompt = f"Goal from the human:\n{goal}\n\nProject memory:\n{memory}\n"
        if files:
            prompt += f"\nReferenced files:\n{files}\n"
        if revision:
            prompt += (
                f"\nThis is revision {revision}. The human requested changes:\n{feedback}\n"
                f"\nPrevious plan results:\n{previous}\n"
            )
        prompt += "\nBreak the goal into tasks and assign each one to a teammate."
        _, plan, _ = await self._call(
            project_id=project_id,
            agent_id=manager.id,
            purpose="plan",
            prompt=prompt,
            kind="plan",
            workflow_id=wf_id,
            meta={"goal": goal, "revision": revision, "feedback": feedback},
        )
        assert isinstance(plan, prompts.Plan)
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            agents = {a.handle: a for a in self._agents(s, project_id)}
            fallback = next((a for a in agents.values() if a.role != "manager"), manager)
            key_to_id: dict[str, str] = {}
            for pt in plan.tasks:
                if pt.key in key_to_id:
                    continue
                assignee = agents.get(pt.assignee.lstrip("@"), fallback)
                deps = [key_to_id[k] for k in pt.depends_on if k in key_to_id]  # earlier tasks only: no cycles
                t = Task(
                    project_id=project_id,
                    workflow_id=wf_id,
                    key=pt.key,
                    revision=wf.revision,
                    title=pt.title,
                    description=pt.description,
                    assignee_id=assignee.id,
                    priority=pt.priority,
                    depends_on=deps,
                    acceptance_criteria=pt.acceptance_criteria,
                    input={"goal": wf.goal, "files": wf.input_files},
                    status="backlog" if deps else "pending",
                )
                s.add(t)
                s.flush()
                key_to_id[pt.key] = t.id
                self.ctx.activity(
                    s,
                    project_id,
                    manager.handle,
                    "task.created",
                    f"{pt.key} '{pt.title}' assigned to @{assignee.handle}",
                    workflow_id=wf_id,
                    task_id=t.id,
                )
                self.ctx.emit(s, project_id, "task.updated", {"id": t.id})
            wf.phase = "executing"
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf_id})
        return True

    async def _execute(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            tasks = list(
                s.scalars(
                    select(Task)
                    .where(Task.workflow_id == wf_id, Task.revision == wf.revision, Task.status != "cancelled")
                    .order_by(Task.created_at)
                )
            )
            by_id = {t.id: t for t in tasks}
            for t in tasks:
                if t.status in ("backlog", "pending"):
                    dep_states = [by_id[d].status if d in by_id else "completed" for d in t.depends_on]
                    if any(st in ("failed", "blocked", "cancelled") for st in dep_states):
                        t.status = "blocked"
                    elif all(st == "completed" for st in dep_states):
                        t.status = "pending" if t.status == "backlog" else t.status
                    self.ctx.emit(s, wf.project_id, "task.updated", {"id": t.id})
            if any(t.status == "waiting_approval" for t in tasks):
                wf.status = "waiting_approval"
                self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})
                return False
            failure: str | None = None
            failed = [t for t in tasks if t.status == "failed"]
            nxt = next((t for t in tasks if t.status == "in_progress"), None) or next(
                (t for t in tasks if t.status == "pending"), None
            )
            if failed:
                failure = f"Task {failed[0].key} failed: {failed[0].error or 'unknown error'}"
            elif nxt is None:
                if tasks and all(t.status == "completed" for t in tasks):
                    wf.phase = "reviewing"
                    self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})
                    return True
                failure = "No task can make progress (blocked dependencies)."
            task_id = nxt.id if nxt else None
        if failure or task_id is None:
            raise AgentCallFailed(failure or "No runnable task.")
        return await self._run_task(wf_id, task_id)

    async def _run_task(self, wf_id: str, task_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            task = s.get(Task, task_id)
            agent = s.get(Agent, task.assignee_id) if task.assignee_id else self._manager(s, wf.project_id)
            needs_output = task.output is None
            if needs_output:
                if task.status != "in_progress":  # in_progress = resuming after a Manual Chat import
                    task.status = "in_progress"
                    task.attempts += 1
                    self.ctx.activity(
                        s,
                        wf.project_id,
                        agent.handle,
                        "task.started",
                        f"Started {task.key} '{task.title}'",
                        workflow_id=wf_id,
                        task_id=task.id,
                    )
                    self.ctx.emit(s, wf.project_id, "task.updated", {"id": task.id})
                prompt = self._task_prompt(s, wf, task)
                meta = {
                    "goal": wf.goal,
                    "task_title": task.title,
                    "revision": wf.revision + (1 if task.feedback else 0),
                }
            project_id, agent_id = wf.project_id, agent.id
        if needs_output:
            try:
                visible, result, _ = await self._call(
                    project_id=project_id,
                    agent_id=agent_id,
                    purpose="execute_task",
                    prompt=prompt,
                    kind="task_output",
                    workflow_id=wf_id,
                    task_id=task_id,
                    meta=meta,
                )
            except AgentCallFailed as e:
                with self.ctx.tx() as s:
                    task = s.get(Task, task_id)
                    task.status = "failed"
                    task.error = str(e)
                    self.ctx.activity(
                        s,
                        project_id,
                        "system",
                        "task.failed",
                        f"{task.key} failed: {e}",
                        workflow_id=wf_id,
                        task_id=task_id,
                    )
                    self.ctx.emit(s, project_id, "task.updated", {"id": task_id})
                raise
            assert isinstance(result, prompts.TaskResult)
            with self.ctx.tx() as s:
                task = s.get(Task, task_id)
                agent = s.get(Agent, agent_id)
                task.output = visible
                task.output_data = {
                    "summary": result.summary,
                    "findings": [f.model_dump() for f in result.findings],
                    "open_questions": result.open_questions,
                    "tool_calls": [_resolve_output_ref(c.model_dump(), visible) for c in result.tool_calls],
                }
                for f in result.findings:
                    # Agents can never mark their own claims as human-confirmed.
                    status = "agent_inferred" if f.verification == "agent_inferred" else "unverified"
                    self.ctx.memory.add(
                        s,
                        project_id,
                        kind="finding",
                        title=f.title,
                        content=f.content,
                        status=status,
                        source=agent.handle,
                        workflow_id=wf_id,
                        task_id=task_id,
                    )
                for q in result.open_questions:
                    self.ctx.memory.add(
                        s,
                        project_id,
                        kind="open_question",
                        title=q[:200],
                        content=q,
                        status="unverified",
                        source=agent.handle,
                        workflow_id=wf_id,
                        task_id=task_id,
                    )
                self.ctx.emit(s, project_id, "memory.updated", {})
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            task = s.get(Task, task_id)
            agent = s.get(Agent, agent_id)
            if self._process_tool_calls(s, wf, task, agent) == "waiting":
                return False
            task.status = "completed"
            task.feedback = None
            summary = (task.output_data or {}).get("summary") or task.title
            self.ctx.memory.add(
                s,
                project_id,
                kind="task_result",
                title=f"{task.key}: {task.title}",
                content=summary,
                status="agent_inferred",
                source=agent.handle,
                workflow_id=wf_id,
                task_id=task_id,
            )
            self.ctx.activity(
                s,
                project_id,
                agent.handle,
                "task.completed",
                f"Completed {task.key} '{task.title}'",
                workflow_id=wf_id,
                task_id=task_id,
            )
            self.ctx.emit(s, project_id, "task.updated", {"id": task_id})
            self.ctx.emit(s, project_id, "memory.updated", {})
        return True

    def _process_tool_calls(self, s: Session, wf: Workflow, task: Task, agent: Agent) -> str:
        data = copy.deepcopy(task.output_data or {})
        calls = data.get("tool_calls", [])
        ws = self.ctx.workspace(wf.project_id)
        result = "done"
        for i, call in enumerate(calls):
            if call.get("state") != "proposed":
                continue
            decision = self.ctx.policy.evaluate(call.get("tool", ""), call.get("args", {}), agent.tools, ws)
            if decision.action == "deny":
                call["state"] = "denied"
                call["error"] = decision.reason
                self.ctx.activity(
                    s,
                    wf.project_id,
                    "system",
                    "tool.denied",
                    f"Blocked {call.get('tool')} from @{agent.handle}: {decision.reason}",
                    workflow_id=wf.id,
                    task_id=task.id,
                )
            elif decision.action == "allow":
                try:
                    call["result"] = self.ctx.tools.execute(call["tool"], call["args"], agent.tools, ws)
                    call["state"] = "executed"
                    self.ctx.activity(
                        s,
                        wf.project_id,
                        agent.handle,
                        "tool.executed",
                        f"{call['tool']}: {call['result']}",
                        workflow_id=wf.id,
                        task_id=task.id,
                    )
                    self.ctx.emit(s, wf.project_id, "files.updated", {})
                except (ToolDenied, WorkspaceError) as e:
                    call["state"] = "failed"
                    call["error"] = str(e)
            else:
                args = call.get("args", {})
                content = args.get("content", "")
                a = Approval(
                    project_id=wf.project_id,
                    workflow_id=wf.id,
                    task_id=task.id,
                    agent_id=agent.id,
                    kind="tool",
                    title=f"{call['tool']} → {args.get('path')}",
                    proposed_action=f"@{agent.handle} wants to run `{call['tool']}` on `{args.get('path')}`.",
                    reason=call.get("reason") or decision.reason,
                    alternatives=[
                        "Reject: the file is not written; the task continues without it",
                        "Request changes: the agent redoes the task with your feedback",
                    ],
                    expected_outcome=f"{decision.reason} ({len(content)} characters).",
                    risk=decision.reason,
                    risk_level="medium",
                    estimated_cost="No model cost; local file write",
                    payload={"tool": call["tool"], "args": args, "call_index": i, "preview": content[:4000]},
                )
                s.add(a)
                s.flush()
                call["state"] = "awaiting_approval"
                call["approval_id"] = a.id
                task.status = "waiting_approval"
                wf.status = "waiting_approval"
                self._system_message(
                    s,
                    wf.project_id,
                    f"Approval needed: @{agent.handle} wants to run {call['tool']} on "
                    f"{args.get('path')}. The task is paused until you decide.",
                    wf.id,
                )
                self.ctx.activity(
                    s, wf.project_id, "system", "approval.requested", a.title, workflow_id=wf.id, task_id=task.id
                )
                self.ctx.emit(s, wf.project_id, "approval.created", {"id": a.id})
                self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf.id})
                result = "waiting"
                break
        task.output_data = data
        self.ctx.emit(s, wf.project_id, "task.updated", {"id": task.id})
        return result

    async def _review(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            reviewer = self._by_role(s, wf.project_id, "reviewer") or self._manager(s, wf.project_id)
            tasks = self._current_tasks(s, wf)
            sections = []
            for t in tasks:
                header = f"### {t.key} {t.title}"
                if t.acceptance_criteria:
                    header += "\nAcceptance criteria:\n" + "\n".join(f"- {c}" for c in t.acceptance_criteria)
                sections.append((header + "\nOutput:", t.output or ""))
            outputs = fit_sections(sections, REVIEW_CONTEXT_CHARS)
            prompt = (
                f"Goal: {wf.goal}\n\nReview your team's task outputs below. Check correctness, "
                f"unsupported claims and gaps against each task's acceptance criteria.{TRUNCATION_NOTE}"
                f"\n\n{outputs}"
            )
            meta = {"task_titles": [t.title for t in tasks], "goal": wf.goal}
            project_id, reviewer_id = wf.project_id, reviewer.id
        await self._call(
            project_id=project_id,
            agent_id=reviewer_id,
            purpose="review",
            prompt=prompt,
            kind="review",
            workflow_id=wf_id,
            meta=meta,
        )
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            wf.phase = "synthesizing"
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf_id})
        return True

    async def _synthesize(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            manager = self._manager(s, wf.project_id)
            tasks = self._current_tasks(s, wf)
            review = s.scalars(
                select(Message)
                .where(Message.workflow_id == wf_id, Message.kind == "review")
                .order_by(Message.created_at.desc())
            ).first()
            summaries = "\n".join(f"- {t.key} {t.title}: {(t.output_data or {}).get('summary', '')}" for t in tasks)
            prompt = (
                f"Goal: {wf.goal}\n\nTask results:\n{summaries}\n\nPeer review:\n"
                f"{fit_sections([('', review.content if review else '(none)')], SYNTHESIS_REVIEW_CHARS)}\n\n"
                "Synthesise one recommendation for the human to approve."
            )
            project_id, manager_id = wf.project_id, manager.id
            meta = {"goal": wf.goal}
        _, proposal, msg_id = await self._call(
            project_id=project_id,
            agent_id=manager_id,
            purpose="synthesize",
            prompt=prompt,
            kind="proposal",
            workflow_id=wf_id,
            meta=meta,
        )
        assert isinstance(proposal, prompts.Proposal)
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            a = Approval(
                project_id=project_id,
                workflow_id=wf_id,
                agent_id=manager_id,
                kind="decision",
                title=proposal.title,
                proposed_action=proposal.proposed_action,
                reason=proposal.reason,
                alternatives=proposal.alternatives,
                expected_outcome=proposal.expected_outcome,
                risk=proposal.risk,
                risk_level=proposal.risk_level,
                estimated_cost=proposal.estimated_cost,
                payload={"message_id": msg_id, "revision": wf.revision},
            )
            s.add(a)
            s.flush()
            wf.phase = "awaiting_decision"
            wf.status = "waiting_approval"
            self._system_message(
                s,
                project_id,
                f"Approval needed: '{proposal.title}'. The workflow is paused "
                "until you approve, reject or request changes.",
                wf_id,
            )
            self.ctx.activity(s, project_id, "system", "approval.requested", proposal.title, workflow_id=wf_id)
            self.ctx.emit(s, project_id, "approval.created", {"id": a.id})
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf_id})
        return False

    async def _report(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            manager = self._manager(s, wf.project_id)
            tasks = self._current_tasks(s, wf)
            agents = {a.id: a for a in self._agents(s, wf.project_id, include_disabled=True)}
            outputs = [
                {
                    "title": t.title,
                    "agent": agents[t.assignee_id].name if t.assignee_id in agents else "",
                    "summary": (t.output_data or {}).get("summary", ""),
                }
                for t in tasks
            ]
            prompt = (
                f"Goal: {wf.goal}\n\nDecision approved by the human:\n{wf.decision_summary}\n\n"
                "Task results:\n"
                + "\n".join(f"- {o['title']} ({o['agent']}): {o['summary']}" for o in outputs)
                + "\n\nWrite the final structured research report in markdown."
            )
            meta = {"goal": wf.goal, "task_outputs": outputs, "decision": wf.decision_summary}
            project_id, manager_id = wf.project_id, manager.id
        visible, _, _ = await self._call(
            project_id=project_id,
            agent_id=manager_id,
            purpose="report",
            prompt=prompt,
            kind="report",
            workflow_id=wf_id,
            meta=meta,
        )
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            ws = self.ctx.workspace(project_id)
            path = ws.write_text(f"reports/report-{wf_id}-r{wf.revision}.md", visible, overwrite=True)
            wf.report_path = path
            wf.status = "completed"
            wf.phase = "done"
            wf.completed_at = utcnow()
            self._system_message(s, project_id, f"Workflow completed. Report saved to `{path}`.", wf_id)
            self.ctx.activity(
                s, project_id, "system", "workflow.completed", f"Report saved to {path}", workflow_id=wf_id
            )
            self.ctx.emit(s, project_id, "files.updated", {})
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf_id})
        return False

    # =========================================================================================
    # Chat (no workflow): @mentions route directly; otherwise the manager answers or hands off.
    # =========================================================================================
    async def _chat_reply(self, project_id: str, content: str) -> None:
        with self.ctx.tx() as s:
            agents = self._agents(s, project_id)
            by_handle = {a.handle.lower(): a for a in agents}
            mentioned: list[Agent] = []
            for h in _MENTION.findall(content):
                a = by_handle.get(h.lower())
                if a and a not in mentioned:
                    mentioned.append(a)
            manager = self._manager(s, project_id)
            recent = list(
                s.scalars(
                    select(Message)
                    .where(Message.project_id == project_id, Message.kind.in_(("chat", "goal")))
                    .order_by(Message.created_at.desc())
                    .limit(20)
                )
            )
            names = {a.id: a.handle for a in self._agents(s, project_id, include_disabled=True)}
            transcript = "\n".join(
                f"{'human' if m.author_type == 'user' else '@' + names.get(m.agent_id or '', 'system')}: "
                f"{_clip(m.content, 1200)}"
                for m in reversed(recent)
            )
            mentioned_ids = [a.id for a in mentioned[:3]]
            manager_id = manager.id
        prompt = f"Recent conversation:\n{transcript}\n\nReply to the human's latest message:\n{content}"
        if mentioned_ids:
            for aid in mentioned_ids:
                await self._chat_turn(
                    project_id, aid, prompt, {"user_message": content, "is_handoff": True}, may_hand_off=False
                )
            return
        await self._chat_turn(
            project_id, manager_id, prompt, {"user_message": content, "is_handoff": False}, may_hand_off=True
        )

    async def _chat_turn(
        self,
        project_id: str,
        agent_id: str,
        prompt: str,
        meta: dict[str, Any],
        *,
        may_hand_off: bool,
        manual_request_id: str | None = None,
    ) -> None:
        """One agent's chat reply; the manager may hand off to a teammate, who then replies in turn."""
        try:
            _, handoff, _ = await self._call(
                project_id=project_id,
                agent_id=agent_id,
                purpose="chat",
                prompt=prompt,
                kind="chat",
                meta=meta,
                manual_request_id=manual_request_id,
                manual_context={"prompt": prompt, "meta": meta, "may_hand_off": may_hand_off},
            )
        except ManualReplyRequired:
            return  # continues in _resume_manual_chat once the human imports the reply
        except (AgentCallFailed, WorkflowBlocked):
            log.info("chat reply failed in project %s", project_id)
            return
        if not (may_hand_off and isinstance(handoff, prompts.Handoff) and handoff.handoff):
            return
        with self.ctx.tx() as s:
            target = next(
                (a for a in self._agents(s, project_id) if a.handle.lower() == handoff.handoff.lstrip("@").lower()),
                None,
            )
            target_id = target.id if target and target.id != agent_id else None
        if target_id:
            ask = handoff.handoff_message or meta.get("user_message", "")
            await self._chat_turn(
                project_id,
                target_id,
                f"{prompt}\n\nThe manager handed this to you: {ask}",
                {"user_message": ask, "is_handoff": True},
                may_hand_off=False,
            )

    # =========================================================================================
    # Manual Chat: the human relays a prompt through a vendor's web app and imports the reply.
    # =========================================================================================
    def import_manual(self, project_id: str, request_id: str, reply: str) -> dict[str, Any]:
        if not reply.strip():
            raise EngineError("The reply is empty.", 400)
        wf_id: str | None = None
        restart = False
        with self.ctx.tx() as s:
            row = s.get(ManualRequest, request_id)
            if row is None or row.project_id != project_id:
                raise EngineError("Manual request not found.", 404)
            if row.status != "pending":
                raise EngineError(f"This request is already {row.status}.", 409)
            if row.workflow_id:
                wf = s.get(Workflow, row.workflow_id)
                if wf is None or wf.status in ("completed", "cancelled", "failed"):
                    raise EngineError(
                        f"The workflow is {wf.status if wf else 'gone'}; nothing waits for this reply.", 409
                    )
                wf_id = wf.id
                if wf.status == "waiting_input":
                    wf.status = "running"
                    wf.error = None
                    restart = True
                    self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
            row.reply = reply
            row.status = "answered"
            row.error = None
            agent = s.get(Agent, row.agent_id) if row.agent_id else None
            self.ctx.activity(
                s,
                project_id,
                "human",
                "manual.imported",
                f"Imported a reply for @{agent.handle if agent else 'agent'} ({row.purpose})",
                workflow_id=row.workflow_id,
                task_id=row.task_id,
            )
            self.ctx.emit(s, project_id, "manual.updated", {"id": row.id})
            out = serialize.manual_request(row)
        if restart and wf_id:
            self.start(wf_id)
        elif wf_id is None:
            self.spawn(self._resume_manual_chat(request_id))
        return out

    async def _resume_manual_chat(self, request_id: str) -> None:
        with self.ctx.tx() as s:
            row = s.get(ManualRequest, request_id)
            if row is None or row.agent_id is None:
                return
            project_id, agent_id, c = row.project_id, row.agent_id, dict(row.context or {})
        await self._chat_turn(
            project_id,
            agent_id,
            c.get("prompt", ""),
            c.get("meta", {}),
            may_hand_off=bool(c.get("may_hand_off")),
            manual_request_id=request_id,
        )

    def _cancel_manual(self, s: Session, wf_id: str) -> None:
        for m in s.scalars(
            select(ManualRequest).where(ManualRequest.workflow_id == wf_id, ManualRequest.status == "pending")
        ):
            m.status = "cancelled"
            self.ctx.emit(s, m.project_id, "manual.updated", {"id": m.id})

    def _wait_for_manual(self, wf_id: str, request_id: str) -> None:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            if wf is None or wf.status != "running":
                return
            wf.status = "waiting_input"
            wf.error = None
            row = s.get(ManualRequest, request_id)
            agent = s.get(Agent, row.agent_id) if row and row.agent_id else None
            self.ctx.activity(
                s,
                wf.project_id,
                "system",
                "workflow.waiting_input",
                f"Waiting for a manual reply for @{agent.handle if agent else 'agent'}",
                workflow_id=wf_id,
            )
            self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})

    @staticmethod
    def _manual_prompt(request_id: str, target: str, system: str, prompt: str) -> str:
        return (
            f"[ResearchOS manual request {request_id}. Paste all of this into a new chat in {target}, "
            "then copy the whole answer back into ResearchOS.]\n\n"
            f"# Your instructions\n\n{system}\n\n# Your input\n\n{prompt}\n\n"
            "Answer in markdown and end with exactly one fenced ```json block that follows the schema above. "
            "When you copy the answer back, the ``` marks may get lost; that is fine as long as the JSON "
            "object is the last thing in the text."
        )

    async def _manual_call(
        self,
        *,
        route: Route,
        project_id: str,
        agent_id: str,
        purpose: str,
        prompt: str,
        kind: str,
        workflow_id: str | None,
        task_id: str | None,
        manual_request_id: str | None,
        manual_context: dict[str, Any] | None,
    ) -> tuple[str, Any, str]:
        """Use an imported reply if one is waiting; otherwise create a prompt for the human to relay."""
        t0 = time.monotonic()
        waiting: str | None = None
        reply: str | None = None
        with self.ctx.tx() as s:
            project = s.get(Project, project_id)
            agent = s.get(Agent, agent_id)
            if workflow_id:
                self._check_budget(s.get(Workflow, workflow_id), self._limits(s, project, workflow_id))
            row: ManualRequest | None = None
            if manual_request_id:
                row = s.get(ManualRequest, manual_request_id)
            elif workflow_id:
                row = s.scalars(
                    select(ManualRequest)
                    .where(
                        ManualRequest.workflow_id == workflow_id,
                        ManualRequest.task_id == task_id if task_id else ManualRequest.task_id.is_(None),
                        ManualRequest.agent_id == agent_id,
                        ManualRequest.purpose == purpose,
                        ManualRequest.status.in_(("pending", "answered")),
                    )
                    .order_by(ManualRequest.created_at.desc())
                ).first()
            if row is not None and row.status == "answered":
                reply = row.reply or ""
                row_id = row.id
            elif row is not None and row.status == "pending":
                waiting = row.id
            else:
                roster = "\n".join(
                    f"- @{a.handle}: {a.name} ({a.role}) - {a.description}" for a in self._agents(s, project_id)
                )
                system = prompts.system_prompt(agent.system_prompt, purpose, roster)
                row = ManualRequest(
                    project_id=project_id,
                    workflow_id=workflow_id,
                    task_id=task_id,
                    agent_id=agent_id,
                    purpose=purpose,
                    kind=kind,
                    target=route.manual_target,
                    reason=route.manual_reason,
                    prompt="",
                    context=manual_context or {},
                )
                s.add(row)
                s.flush()
                row.prompt = self._manual_prompt(row.id, route.manual_target, system, prompt)
                waiting = row.id
                self._system_message(
                    s,
                    project_id,
                    f"@{agent.handle}'s {purpose.replace('_', ' ')} is waiting for you in the Manual inbox: copy the "
                    f"prompt into {route.manual_target}, then import the answer. ({route.manual_reason})",
                    workflow_id,
                )
                self.ctx.activity(
                    s,
                    project_id,
                    "system",
                    "manual.created",
                    f"Manual prompt for @{agent.handle} ({purpose})",
                    workflow_id=workflow_id,
                    task_id=task_id,
                )
                self.ctx.emit(s, project_id, "manual.updated", {"id": row.id})
        if waiting:
            raise ManualReplyRequired(waiting)
        assert reply is not None
        try:
            visible, data, reason = prompts.split_reply_detailed(reply)
            parsed = prompts.parse_output(purpose, data, reason)
            if not visible:
                visible = prompts.fallback_visible(purpose, parsed)
        except prompts.OutputError as e:
            with self.ctx.tx() as s:
                old = s.get(ManualRequest, row_id)
                old.status = "invalid"
                old.error = str(e)
                again = ManualRequest(
                    project_id=old.project_id,
                    workflow_id=old.workflow_id,
                    task_id=old.task_id,
                    agent_id=old.agent_id,
                    purpose=old.purpose,
                    kind=old.kind,
                    target=old.target,
                    reason=f"The previous reply could not be used: {e}",
                    prompt=old.prompt,
                    context=old.context,
                )
                s.add(again)
                s.flush()
                self._system_message(
                    s,
                    project_id,
                    f"The imported reply could not be used ({e}). The prompt is back in the Manual inbox.",
                    workflow_id,
                )
                self.ctx.emit(s, project_id, "manual.updated", {"id": again.id})
                again_id = again.id
            raise ManualReplyRequired(again_id) from e
        with self.ctx.tx() as s:
            msg = Message(
                project_id=project_id,
                workflow_id=workflow_id,
                task_id=task_id,
                author_type="agent",
                agent_id=agent_id,
                kind=kind,
                content=visible,
                data={**(data or {}), "via": "manual"},
                status="complete",
                simulated=False,
            )
            s.add(msg)
            s.flush()
            r = s.get(ManualRequest, row_id)
            r.status = "consumed"
            r.message_id = msg.id
            self.ctx.emit(s, project_id, "message.created", serialize.message(msg))
            self.ctx.emit(s, project_id, "manual.updated", {"id": row_id})
            msg_id = msg.id
        self._record_call(
            project_id, workflow_id, task_id, agent_id, "manual", "manual", purpose, False, None, t0, billing="manual"
        )
        return visible, parsed, msg_id

    # =========================================================================================
    # The single place where models are called.
    # =========================================================================================
    async def _call(
        self,
        *,
        project_id: str,
        agent_id: str,
        purpose: str,
        prompt: str,
        kind: str,
        meta: dict[str, Any],
        workflow_id: str | None = None,
        task_id: str | None = None,
        manual_request_id: str | None = None,
        manual_context: dict[str, Any] | None = None,
    ) -> tuple[str, Any, str]:
        with self.ctx.tx() as s:
            project = s.get(Project, project_id)
            agent = s.get(Agent, agent_id)
            mode, cli, api_provider = project.mode, effective_cli(agent.cli, agent.role), agent.provider
        try:
            route = await self.ctx.providers.route(api_provider, cli, mode)
        except ProviderError as e:
            raise AgentCallFailed(str(e)) from e
        if route.provider is None:
            return await self._manual_call(
                route=route,
                project_id=project_id,
                agent_id=agent_id,
                purpose=purpose,
                prompt=prompt,
                kind=kind,
                workflow_id=workflow_id,
                task_id=task_id,
                manual_request_id=manual_request_id,
                manual_context=manual_context,
            )
        provider = route.provider
        with self.ctx.tx() as s:
            project = s.get(Project, project_id)
            agent = s.get(Agent, agent_id)
            limits = self._limits(s, project, workflow_id)
            if workflow_id:
                self._check_budget(s.get(Workflow, workflow_id), limits)
            roster = self._agents(s, project_id)
            roster_text = "\n".join(f"- @{a.handle}: {a.name} ({a.role}) - {a.description}" for a in roster)
            system = prompts.system_prompt(agent.system_prompt, purpose, roster_text)
            agent.status = "working"
            self.ctx.emit(s, project_id, "agent.updated", {"id": agent.id})
            msg = Message(
                project_id=project_id,
                workflow_id=workflow_id,
                task_id=task_id,
                author_type="agent",
                agent_id=agent.id,
                kind=kind,
                status="streaming",
                simulated=provider.simulated,
            )
            s.add(msg)
            s.flush()
            self.ctx.emit(s, project_id, "message.created", serialize.message(msg))
            msg_id = msg.id
            request = ModelRequest(
                system=system,
                messages=[ChatTurn("user", prompt)],
                # Subscription CLIs take a model alias ("" = the CLI's default); API mode the API model id.
                model=(agent.cli_model or "") if route.billing == "subscription" else agent.model,
                max_output_tokens=agent.max_output_tokens,
                reasoning_effort=agent.reasoning_effort,
                metadata={
                    **meta,
                    "purpose": purpose,
                    "role": agent.role,
                    "roster": [{"handle": a.handle, "role": a.role} for a in roster],
                },
            )
            provider_name = provider.name
            model_label = request.model or f"{cli} default"
        billing = route.billing
        session_id: str | None = None
        retry_limit = int(limits.get("retry_limit", 2))
        attempt = 0
        text = ""
        try:
            while True:
                attempt += 1
                text = ""
                usage = None
                t0 = time.monotonic()
                try:
                    async for ev in stream_with_timeouts(
                        provider.stream(request),
                        idle_s=self.ctx.settings.provider_idle_timeout_s,
                        total_s=self.ctx.settings.provider_timeout_s,
                        should_stop=(lambda: workflow_id in self._stop) if workflow_id else None,
                    ):
                        if workflow_id and workflow_id in self._stop:
                            raise Interrupted()
                        if ev.type == "delta" and ev.text:
                            text += ev.text
                            self.ctx.bus.publish(project_id, "message.delta", {"id": msg_id, "text": ev.text})
                        elif ev.type == "done":
                            usage = ev.usage
                            session_id = ev.session_id
                    visible, data, reason = prompts.split_reply_detailed(text)
                    parsed = prompts.parse_output(purpose, data, reason)
                    if not visible:
                        visible = prompts.fallback_visible(purpose, parsed)
                except GatewayBlocked as e:
                    if e.started:
                        self._record_call(
                            project_id,
                            workflow_id,
                            task_id,
                            agent_id,
                            provider_name,
                            model_label,
                            purpose,
                            False,
                            e.usage,
                            t0,
                            error=str(e),
                            billing=billing,
                        )
                    reason = str(e)
                    if e.resets_at:
                        reason += f" Resets at {time.strftime('%Y-%m-%d %H:%M', time.localtime(e.resets_at))}."
                    with self.ctx.tx() as s:
                        m = s.get(Message, msg_id)
                        m.status = "stopped"
                        m.content = (
                            text + "\n\n" if text else ""
                        ) + f"**Paused by the Agent Gateway ({e.kind}):** {reason}"
                        s.get(Agent, agent_id).status = "idle"
                        self.ctx.activity(
                            s,
                            project_id,
                            "system",
                            f"gateway.{e.kind}",
                            f"@{agent.handle}: {reason}",
                            workflow_id=workflow_id,
                            task_id=task_id,
                        )
                        self.ctx.emit(s, project_id, "message.updated", serialize.message(m))
                        self.ctx.emit(s, project_id, "agent.updated", {"id": agent_id})
                    raise WorkflowBlocked(reason) from e
                except (ProviderError, TimeoutError, prompts.OutputError) as e:
                    err = str(e) or "The model call timed out."
                    retryable = not isinstance(e, ProviderError) or e.retryable
                    # A failed call is still billed: keep whatever usage the provider reported.
                    billed = usage or getattr(e, "usage", None)
                    self._record_call(
                        project_id,
                        workflow_id,
                        task_id,
                        agent_id,
                        provider_name,
                        model_label,
                        purpose,
                        provider.simulated,
                        billed,
                        t0,
                        error=err,
                        billing=billing,
                    )
                    if retryable and attempt <= retry_limit:
                        with self.ctx.tx() as s:
                            m = s.get(Message, msg_id)
                            m.content = ""
                            self.ctx.activity(
                                s,
                                project_id,
                                "system",
                                "model.retry",
                                f"Retrying @{agent.handle} ({attempt}/{retry_limit}): {err}",
                                workflow_id=workflow_id,
                                task_id=task_id,
                            )
                            self.ctx.emit(s, project_id, "message.updated", serialize.message(m))
                        await asyncio.sleep(self.ctx.settings.retry_backoff_s * attempt)
                        if workflow_id:
                            with self.ctx.tx() as s:
                                self._check_budget(s.get(Workflow, workflow_id), limits)
                        continue
                    with self.ctx.tx() as s:
                        m = s.get(Message, msg_id)
                        m.status = "error"
                        m.content = f"**Model call failed** after {attempt} attempt(s): {err}"
                        if text:
                            # Kept for diagnosis; shown only via the API, not rendered in chat.
                            m.data = {"raw_reply_tail": text[-3000:]}
                        s.get(Agent, agent_id).status = "idle"
                        self.ctx.activity(
                            s,
                            project_id,
                            "system",
                            "model.failed",
                            f"@{agent.handle}: {err}",
                            workflow_id=workflow_id,
                            task_id=task_id,
                        )
                        self.ctx.emit(s, project_id, "message.updated", serialize.message(m))
                        self.ctx.emit(s, project_id, "agent.updated", {"id": agent_id})
                    raise AgentCallFailed(err) from e
                break
        except (Interrupted, BudgetExceeded, asyncio.CancelledError) as e:
            if not isinstance(e, asyncio.CancelledError):
                with self.ctx.tx() as s:
                    m = s.get(Message, msg_id)
                    m.status = "stopped"
                    m.content = (text + "\n\n" if text else "") + "*Stopped before completion.*"
                    s.get(Agent, agent_id).status = "idle"
                    self.ctx.emit(s, project_id, "message.updated", serialize.message(m))
                    self.ctx.emit(s, project_id, "agent.updated", {"id": agent_id})
            raise
        self._record_call(
            project_id,
            workflow_id,
            task_id,
            agent_id,
            provider_name,
            model_label,
            purpose,
            provider.simulated,
            usage,
            t0,
            billing=billing,
            session_id=session_id,
        )
        with self.ctx.tx() as s:
            m = s.get(Message, msg_id)
            m.content = visible
            m.data = {**(data or {}), "via": billing} if billing != "simulated" else (data or {})
            m.status = "complete"
            s.get(Agent, agent_id).status = "idle"
            self.ctx.emit(s, project_id, "message.updated", serialize.message(m))
            self.ctx.emit(s, project_id, "agent.updated", {"id": agent_id})
        return visible, parsed, msg_id

    def _record_call(
        self,
        project_id,
        workflow_id,
        task_id,
        agent_id,
        provider,
        model,
        purpose,
        simulated,
        usage,
        t0,
        error: str | None = None,
        billing: str | None = None,
        session_id: str | None = None,
    ) -> None:
        tin = usage.input_tokens if usage else None
        tout = usage.output_tokens if usage else None
        if billing in ("subscription", "manual"):
            cost: float | None = 0.0  # no extra charge: covered by the plan, or answered in a web app
        else:
            cost = None if simulated else self.ctx.providers.prices.estimate(model, tin, tout)
        with self.ctx.tx() as s:
            s.add(
                ModelCall(
                    project_id=project_id,
                    workflow_id=workflow_id,
                    task_id=task_id,
                    agent_id=agent_id,
                    provider=provider,
                    model=model,
                    purpose=purpose,
                    simulated=simulated,
                    ok=error is None,
                    error=error,
                    tokens_in=tin,
                    tokens_out=tout,
                    cost_usd=cost,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    billing=billing,
                    session_id=session_id,
                )
            )
            if workflow_id:
                wf = s.get(Workflow, workflow_id)
                wf.iterations += 1
                # A real call that failed without reporting usage may still have been billed,
                # so totals become "unavailable" rather than silently too low.
                unknown_billing = error is None or not simulated
                if tin is None or tout is None:
                    if unknown_billing:
                        wf.tokens_known = False
                else:
                    wf.tokens_in += tin
                    wf.tokens_out += tout
                if cost is None:
                    if unknown_billing:
                        wf.cost_known = False
                else:
                    wf.cost_usd += cost
                self.ctx.emit(s, project_id, "workflow.updated", {"id": workflow_id})
            self.ctx.emit(s, project_id, "usage.updated", {})

    def _check_budget(self, wf: Workflow, limits: dict[str, Any]) -> None:
        if wf.iterations >= int(limits["max_iterations"]):
            raise BudgetExceeded(f"Reached the limit of {limits['max_iterations']} model calls for this workflow.")
        if wf.tokens_in + wf.tokens_out >= int(limits["max_tokens"]):
            raise BudgetExceeded(f"Reached the token budget ({limits['max_tokens']} tokens).")
        if wf.cost_usd >= float(limits["max_cost_usd"]):
            raise BudgetExceeded(f"Reached the estimated cost budget (${limits['max_cost_usd']}).")
        started = self._run_started.get(wf.id)
        active = wf.active_seconds + (time.monotonic() - started if started else 0)
        if active >= float(limits["timeout_s"]):
            raise BudgetExceeded(f"Reached the execution time limit ({limits['timeout_s']} s).")

    # =========================================================================================
    # Helpers
    # =========================================================================================
    @staticmethod
    def _limits(s: Session, project: Project, workflow_id: str | None) -> dict[str, Any]:
        limits = {**DEFAULT_LIMITS, **(project.limits or {})}
        if workflow_id:
            limits.update(s.get(Workflow, workflow_id).limits or {})
        return limits

    def _pause_for_limit(self, wf_id: str, reason: str, hint: str | None = None) -> None:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            if wf is None or wf.status != "running":
                return
            wf.status = "paused"
            wf.error = reason
            self._reset_unfinished_tasks(s, wf_id)
            self._system_message(
                s,
                wf.project_id,
                f"Workflow paused safely: {reason} "
                + (hint or "Raise the limit in the workflow settings and resume, or cancel it."),
                wf_id,
            )
            self.ctx.activity(s, wf.project_id, "system", "workflow.limit", reason, workflow_id=wf_id)
            self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})

    def _fail(self, wf_id: str, reason: str) -> None:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            if wf is None or wf.status != "running":
                return
            wf.status = "failed"
            wf.error = reason
            for a in s.scalars(select(Agent).where(Agent.project_id == wf.project_id, Agent.status != "idle")):
                a.status = "idle"
            self._system_message(s, wf.project_id, f"Workflow failed: {reason} You can retry it.", wf_id)
            self.ctx.activity(s, wf.project_id, "system", "workflow.failed", reason, workflow_id=wf_id)
            self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})

    def _reset_unfinished_tasks(self, s: Session, wf_id: str) -> None:
        """A task whose model call was cut off has no output yet; it goes back to pending."""
        for t in s.scalars(select(Task).where(Task.workflow_id == wf_id, Task.status == "in_progress")):
            if t.output is None:
                t.status = "pending"
                self.ctx.emit(s, t.project_id, "task.updated", {"id": t.id})

    def _system_message(self, s: Session, project_id: str, text: str, wf_id: str | None = None) -> None:
        m = Message(project_id=project_id, workflow_id=wf_id, author_type="system", kind="event", content=text)
        s.add(m)
        s.flush()
        self.ctx.emit(s, project_id, "message.created", serialize.message(m))

    @staticmethod
    def _get_wf(s: Session, project_id: str, wf_id: str) -> Workflow:
        wf = s.get(Workflow, wf_id)
        if wf is None or wf.project_id != project_id:
            raise EngineError("Workflow not found.", 404)
        return wf

    @staticmethod
    def _agents(s: Session, project_id: str, include_disabled: bool = False) -> list[Agent]:
        stmt = select(Agent).where(Agent.project_id == project_id)
        if not include_disabled:
            stmt = stmt.where(Agent.enabled.is_(True))
        return list(s.scalars(stmt.order_by(Agent.position)))

    def _by_role(self, s: Session, project_id: str, role: str) -> Agent | None:
        return next((a for a in self._agents(s, project_id) if a.role == role), None)

    def _manager(self, s: Session, project_id: str) -> Agent:
        m = self._by_role(s, project_id, "manager")
        if m is None:
            raise AgentCallFailed("The project has no enabled agent with the manager role.")
        return m

    @staticmethod
    def _current_tasks(s: Session, wf: Workflow) -> list[Task]:
        return list(
            s.scalars(
                select(Task)
                .where(Task.workflow_id == wf.id, Task.revision == wf.revision, Task.status == "completed")
                .order_by(Task.created_at)
            )
        )

    def _task_prompt(self, s: Session, wf: Workflow, task: Task) -> str:
        parts = [f"Overall goal: {wf.goal}", f"\nYour task ({task.key}): {task.title}", task.description]
        if task.acceptance_criteria:
            parts.append("\nAcceptance criteria:\n" + "\n".join(f"- {c}" for c in task.acceptance_criteria))
        if task.feedback:
            parts.append(f"\nThe human asked for changes to your previous attempt:\n{task.feedback}")
        if wf.feedback:
            parts.append(f"\nHuman feedback on the previous plan:\n{wf.feedback}")
        deps = [d for d in (s.get(Task, i) for i in task.depends_on) if d is not None]
        if deps:
            parts.append(f"\nResults of tasks you depend on:{TRUNCATION_NOTE}")
            parts.append(
                fit_sections([(f"### {d.key} {d.title}", d.output or "") for d in deps], DEPENDENCY_CONTEXT_CHARS)
            )
        parts.append("\nProject memory:\n" + self.ctx.memory.context_for(s, wf.project_id, f"{task.title} {wf.goal}"))
        files = self._files_context(wf.project_id, wf.input_files)
        if files:
            parts.append(f"\nReferenced files:\n{files}")
        return "\n".join(parts)

    def _files_context(self, project_id: str, files: list[str]) -> str:
        ws = self.ctx.workspace(project_id)
        out = []
        for f in files[:5]:
            try:
                text, truncated = ws.read_text(f, max_bytes=20_000)
            except WorkspaceError:
                continue
            out.append(prompts.untrusted(f, text + ("\n[truncated]" if truncated else "")))
        return "\n".join(out)


async def stream_with_timeouts(
    gen: AsyncIterator[StreamEvent],
    *,
    idle_s: float,
    total_s: float,
    should_stop: Callable[[], bool] | None = None,
    poll_s: float = 0.5,
):
    """Yield events from a provider stream; fail if it goes silent for `idle_s` or runs past `total_s`.

    `should_stop` is polled while waiting, so a pause or cancel interrupts even a silent stream. The
    pending read is cancelled and the generator closed, which lets CLI adapters kill their process.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + total_s
    it = gen.__aiter__()
    pending: asyncio.Future[StreamEvent] | None = None
    try:
        while True:
            pending = asyncio.ensure_future(it.__anext__())
            idle_deadline = loop.time() + idle_s
            while not pending.done():
                now = loop.time()
                if now >= deadline:
                    raise TimeoutError(f"The model call exceeded {total_s:.0f} s.")
                if now >= idle_deadline:
                    raise TimeoutError(f"The provider sent no data for {idle_s:.0f} s.")
                await asyncio.wait({pending}, timeout=min(poll_s, deadline - now, idle_deadline - now))
                if should_stop is not None and should_stop():
                    raise Interrupted()
            try:
                ev = pending.result()
            except StopAsyncIteration:
                pending = None
                return
            pending = None
            yield ev
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        aclose = getattr(it, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception:  # noqa: BLE001 - closing a broken stream must not mask the real error
                pass


def _resolve_output_ref(call: dict[str, Any], visible: str) -> dict[str, Any]:
    """A tool call may write the reply's own markdown with content "@output" instead of repeating it."""
    args = dict(call.get("args") or {})
    if args.get("content") == prompts.OUTPUT_REF:
        args["content"] = visible
    return {**call, "args": args, "state": "proposed"}


# Context budgets (characters) for passing one agent's work to another. Short outputs are passed in
# full; only when the total exceeds the budget are the longest outputs cut, each to a fair share,
# with a visible marker so the reader knows the text was shortened by the platform.
REVIEW_CONTEXT_CHARS = 60_000
DEPENDENCY_CONTEXT_CHARS = 24_000
SYNTHESIS_REVIEW_CHARS = 12_000
TRUNCATION_NOTE = (
    " A line starting with '[truncated by ResearchOS' means the platform shortened that text to fit "
    "your context; it is not a defect in the work."
)


def fit_sections(sections: list[tuple[str, str]], budget: int) -> str:
    """Join (header, body) pairs, giving each body a fair share of `budget` (water-filling)."""
    lengths = [len(body) for _, body in sections]
    allowance = [0] * len(sections)
    remaining = budget
    order = sorted(range(len(sections)), key=lambda i: lengths[i])
    for pos, i in enumerate(order):
        share = remaining // (len(order) - pos)
        allowance[i] = min(lengths[i], share)
        remaining -= allowance[i]
    out = []
    for (header, body), keep in zip(sections, allowance, strict=True):
        text = body
        if keep < len(body):
            text = body[:keep].rstrip() + f"\n[truncated by ResearchOS: showing {keep:,} of {len(body):,} characters]"
        out.append(f"{header}\n{text}" if header else text)
    return "\n\n".join(out)


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + " ..."
