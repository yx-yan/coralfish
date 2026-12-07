"""Workflow engine: an explicit state machine persisted in SQLite.

    planning -> executing -> reviewing -> [judging] -> synthesizing -> awaiting_decision -> reporting -> done
                   |                                           |
                   +-- tool call needs approval (pause)        +-- approve / reject / request changes

With autopilot on (ADR 0012), `judging` checks the goal's completion criteria and, when they are not
met, re-plans by itself (back to planning) for a limited number of rounds.

Any step can also stop in `waiting_input` (Manual Chat: a prompt waits for the human to relay it
through a vendor's web app and import the reply) or `paused` (the Agent Gateway blocked a call:
plan limit reached, extra usage, sign-in). Both resume from the saved state.

Each step reads its state from the database, does one unit of work and writes the result back
before the next step starts, so a restart resumes at the last completed step. Waiting for a human is
a database state (`waiting_approval`), not a coroutine that has to survive a restart. Approvals are
enforced here and in `ToolExecutor`, never by prompt text.

`Engine` keeps the runner, the public operations and shared helpers; the rest lives in mixins by
concern: `phases` (plan to report, itself split into `planning`, `execution`, `coding` and `review`),
`approvals`, `chat`, `manual` (Manual Chat) and `calls` (the single place where models are called).
`common` holds the exceptions, `text` the context budgets.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import permissions
from app.models import Agent, Approval, Message, Project, Task, Workflow, utcnow
from app.orchestration import prompts
from app.orchestration.approvals import ApprovalsMixin
from app.orchestration.calls import CallsMixin
from app.orchestration.chat import ChatMixin
from app.orchestration.common import (
    OPEN_TASK,
    AgentCallFailed,
    BudgetExceeded,
    EngineError,
    Interrupted,
    ManualReplyRequired,
    WorkflowBlocked,
)
from app.orchestration.experiments import ExperimentsMixin
from app.orchestration.manual import ManualChatMixin
from app.orchestration.phases import PhasesMixin
from app.orchestration.staffing import StaffingMixin
from app.orchestration.text import (
    DEPENDENCY_CONTEXT_CHARS,
    FULL_READ_ROUNDS,
    READ_ROUNDS,
    REPO_READS_CONTEXT_CHARS,
    TRUNCATION_NOTE,
    fit_sections,
)
from app.services import serialize
from app.services.context import DEFAULT_LIMITS
from app.services.repo import RepoView
from app.services.workspace import WorkspaceError

if TYPE_CHECKING:
    from app.services.context import AppContext

log = logging.getLogger("coralfish.engine")


def _read_label(call: dict[str, Any]) -> str:
    args = call.get("args") or {}
    target = str(args.get("path") or args.get("query") or "")[:200]
    return f"{call['tool']} {target}".replace('"', "'").strip()


class Engine(PhasesMixin, StaffingMixin, ExperimentsMixin, ApprovalsMixin, ChatMixin, ManualChatMixin, CallsMixin):
    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self._runs: dict[str, asyncio.Task[None]] = {}
        self._restart: set[str] = set()
        self._stop: set[str] = set()
        self._run_started: dict[str, float] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self._job_loop_task: asyncio.Task[None] | None = None
        self._job_cancels: dict[str, threading.Event] = {}
        self._inflight: dict[str, int] = {}  # model calls running now, per workflow
        self._handlers: dict[str, Callable[[str], Awaitable[bool]]] = {
            "planning": self._plan,
            "staffing": self._staff,
            "executing": self._execute,
            "reviewing": self._review,
            "judging": self._judge,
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
        """After a restart: repair half-finished rows and resume workflows that were running. Jobs
        that were running are marked interrupted, never restarted."""
        running: list[str] = self._recover_jobs()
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
        self,
        project_id: str,
        content: str,
        mode: str = "chat",
        files: list[str] | None = None,
        thread: str = "team",
        done_when: str = "",
    ) -> dict[str, Any]:
        """A human message. `thread` is "team" or the id of an enabled agent of this project, for a
        direct conversation with it; goals always go to the team."""
        content = content.strip()
        if not content:
            raise EngineError("Message is empty.")
        if thread != "team":
            if mode == "goal":
                raise EngineError("A goal goes to the whole team.")
            with self.ctx.tx() as s:
                agent = s.get(Agent, thread)
                if agent is None or agent.project_id != project_id or not agent.enabled:
                    raise EngineError("No such agent in this project.", 404)
        if done_when.strip() and mode != "goal":
            raise EngineError("Completion criteria belong to a goal.")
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
                thread=thread,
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
                    done_when=done_when.strip() or None,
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
            self.spawn(self._chat_reply(project_id, content, thread))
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
            self._cancel_workflow_jobs(s, wf.id)
            self._retire_temporary(s, wf)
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

    def _request_approval(
        self,
        s: Session,
        wf: Workflow,
        *,
        kind: str,
        title: str,
        proposed_action: str,
        reason: str = "",
        alternatives: list[str] | None = None,
        expected_outcome: str = "",
        risk: str = "",
        risk_level: str = "medium",
        estimated_cost: str | None = None,
        payload: dict[str, Any] | None = None,
        task_id: str | None = None,
        agent_id: str | None = None,
        system_note: str | None = None,
    ) -> Approval:
        a = Approval(
            project_id=wf.project_id,
            workflow_id=wf.id,
            task_id=task_id,
            agent_id=agent_id,
            kind=kind,
            title=title,
            proposed_action=proposed_action,
            reason=reason,
            alternatives=alternatives or [],
            expected_outcome=expected_outcome,
            risk=risk,
            risk_level=risk_level,
            estimated_cost=estimated_cost,
            payload=payload or {},
        )
        s.add(a)
        s.flush()
        if system_note:
            self._system_message(s, wf.project_id, system_note, wf.id)
        self.ctx.activity(s, wf.project_id, "system", "approval.requested", a.title, workflow_id=wf.id, task_id=task_id)
        self.ctx.emit(s, wf.project_id, "approval.created", {"id": a.id})
        return a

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

    def _task_prompt(self, s: Session, wf: Workflow, task: Task, coding_note: str = "") -> str:
        parts = [f"Overall goal: {wf.goal}", f"\nYour task ({task.key}): {task.title}", task.description]
        if task.acceptance_criteria:
            parts.append("\nAcceptance criteria:\n" + "\n".join(f"- {c}" for c in task.acceptance_criteria))
        if task.feedback:
            previous = (task.input or {}).get("previous_output")
            if previous:
                parts.append(f"\nYour previous attempt:\n{prompts.untrusted('previous attempt', previous)}")
            if (task.input or {}).get("feedback_from") == "review":
                parts.append(
                    f"\nA teammate's review asked for changes to your previous attempt. Fix every point below "
                    f"and give the complete corrected result, not only the changes:\n{task.feedback}"
                )
            else:
                parts.append(f"\nThe human asked for changes to your previous attempt:\n{task.feedback}")
        if wf.feedback:
            parts.append(f"\nHuman feedback on the previous plan:\n{wf.feedback}")
        deps = [d for d in (s.get(Task, i) for i in task.depends_on) if d is not None]
        if deps:
            parts.append(f"\nResults of tasks you depend on:{TRUNCATION_NOTE}")
            parts.append(
                fit_sections([(f"### {d.key} {d.title}", d.output or "") for d in deps], DEPENDENCY_CONTEXT_CHARS)
            )
            observed = self._observed(s, deps)
            if observed:
                parts.append(observed)
        parts.append("\nProject memory:\n" + self.ctx.memory.context_for(s, wf.project_id, f"{task.title} {wf.goal}"))
        files = self._files_context(wf.project_id, wf.input_files)
        if files:
            parts.append(f"\nReferenced files:\n{files}")
        repo = self.ctx.repo(s, wf.project_id)
        if coding_note:
            parts.append(coding_note)  # a coding agent reads the worktree itself; no read rounds
        elif repo is not None:
            allow = self._read_permission(s, wf.project_id, task)
            if allow is None:
                parts.append(
                    f"\nA repository '{repo.name}' is attached, but this task has no permission to read it. "
                    "Do not request reads."
                )
            else:
                parts.append(self._repo_context(repo, (task.input or {}).get("reads", []), allow))
        if not coding_note:
            in_place = s.get(Project, wf.project_id).placement == "folder"
            parts.append(prompts.IN_PLACE_LAYOUT if in_place else prompts.FOLDER_LAYOUT)
            parts.append(self._experiment_context(s, wf, task))
        if task.grants:
            parts.append(f"\nYour permissions for this task (set by the platform): {permissions.describe(task.grants)}")
        return "\n".join(parts)

    def _read_permission(self, s: Session, project_id: str, task: Task) -> Callable[[str], bool] | None:
        """Which repository paths this task may read now: its grants within the current ceiling."""
        project = s.get(Project, project_id)
        return permissions.path_checker(task.grants, permissions.ceiling(project.permissions), "repo.read")

    @staticmethod
    def _repo_context(repo: RepoView, reads: list[dict[str, Any]], allow: Callable[[str], bool] | None = None) -> str:
        """The attached repository, the results of earlier read rounds and how many rounds are left."""
        left = READ_ROUNDS - len(reads)
        if not reads:
            out = [
                f"\nAttached repository '{repo.name}' (read-only). Every file you can read, with its size:",
                prompts.untrusted(f"{repo.name}/", repo.tree(allow=allow)),
            ]
        else:  # the full list was in the first prompt; a folder map is enough to orient later rounds
            out = [
                f"\nAttached repository '{repo.name}' (read-only). Folders (use repo.list for their files):",
                prompts.untrusted(f"{repo.name}/", repo.folders(allow=allow)),
            ]
        # Only the latest rounds are shown in full; earlier rounds keep the agent's own notes. Resending
        # every earlier result each round made prompts grow with the square of the rounds.
        older, recent = reads[:-FULL_READ_ROUNDS], reads[-FULL_READ_ROUNDS:]
        if older:
            lines = []
            for r in older:
                read = ", ".join(_read_label(c) for c in r["calls"])
                lines.append(f"- Round {r['round']} ({read}). Your notes: {r.get('notes') or '(none)'}")
            out.append(
                "\nEarlier read rounds (results no longer shown; request a file again if you need its exact "
                "text):\n" + "\n".join(lines)
            )
        if recent:
            sections = []
            for r in recent:
                if r.get("notes"):
                    sections.append((f"### Round {r['round']}: your notes", r["notes"]))
                for c in r["calls"]:
                    label = _read_label(c)
                    body = c.get("result") if "result" in c else f"[refused: {c.get('error')}]"
                    sections.append((f"### Round {r['round']}: {label}", prompts.untrusted(label, body or "")))
            out.append(f"\nResults of your latest reads:{TRUNCATION_NOTE}")
            out.append(fit_sections(sections, REPO_READS_CONTEXT_CHARS))
        if left > 0:
            out.append(
                f"\nYou may request up to {left} more read round(s) with 'reads' before answering. Ask for "
                "everything you need in as few rounds as possible: name files from the list above directly, "
                "up to 10 per round. Only the latest two rounds stay in full, so keep notes of what you need."
            )
        else:
            out.append("\nYou have used every read round: answer now with what you have and leave 'reads' empty.")
        return "\n".join(out)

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
