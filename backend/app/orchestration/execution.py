"""Executing tasks: parallel batches, one task's agent call, repository read rounds and tool calls."""

from __future__ import annotations

import asyncio
import copy
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import permissions
from app.agents import effective_cli
from app.models import Agent, Message, Project, Task, Workflow
from app.orchestration import prompts
from app.orchestration.common import (
    AgentCallFailed,
    BudgetExceeded,
    Interrupted,
    ManualReplyRequired,
    WorkflowBlocked,
)
from app.orchestration.text import (
    READ_ROUNDS,
    resolve_output_ref,
)
from app.services import serialize
from app.services.workspace import WorkspaceError
from app.services.worktree import WorktreeError
from app.tools import ToolDenied, run_repo_read

if TYPE_CHECKING:
    from app.services.context import AppContext
from app.orchestration.coding import CODING_CLIS

# The order in which parallel tasks' failures decide the workflow's fate: a pause or cancel by the
# human first, then a failed task, then limits, then a wait for a manual reply.
SEVERITY = (Interrupted, AgentCallFailed, BudgetExceeded, WorkflowBlocked, ManualReplyRequired)


def most_serious(errors: list[BaseException]) -> BaseException:
    for kind in SEVERITY:
        for e in errors:
            if isinstance(e, kind):
                return e
    return errors[0]


class ExecutionMixin:
    """Runs the plan's tasks, in parallel where their dependencies allow."""

    ctx: AppContext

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
                if t.status in ("backlog", "pending", "blocked"):
                    dep_states = [by_id[d].status if d in by_id else "completed" for d in t.depends_on]
                    if any(st in ("failed", "blocked", "cancelled") for st in dep_states):
                        t.status = "blocked"
                    elif all(st == "completed" for st in dep_states):
                        t.status = "pending"
                    elif t.status == "blocked":  # what it waits for is being tried again
                        t.status = "backlog"
                    self.ctx.emit(s, wf.project_id, "task.updated", {"id": t.id})
            failure: str | None = None
            failed = [t for t in tasks if t.status == "failed"]
            # Resumed tasks first, then new ones. A task waiting for a human or for its runs does not
            # hold back the others: the workflow waits only when nothing else can run.
            runnable = [t for t in tasks if t.status == "in_progress"] + [t for t in tasks if t.status == "pending"]
            if failed:
                failure = f"Task {failed[0].key} failed: {failed[0].error or 'unknown error'}"
            elif not runnable:
                if tasks and all(t.status == "completed" for t in tasks):
                    wf.phase = "reviewing"
                    self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})
                    return True
                for waiting in ("waiting_approval", "waiting_job"):  # a human first, then runs
                    if any(t.status == waiting for t in tasks):
                        wf.status = waiting
                        self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})
                        return False
                failure = "No task can make progress (blocked dependencies)."
            batch = [] if failure else self._batch(s, wf, runnable)
        if failure or not batch:
            raise AgentCallFailed(failure or "No runnable task.")
        if len(batch) == 1:
            await self._run_task(wf_id, batch[0])
            return True  # the next pass decides whether the workflow waits
        with self.ctx.tx() as s:
            keys = ", ".join(s.get(Task, t).key for t in batch)
            wf = s.get(Workflow, wf_id)
            self.ctx.activity(
                s, wf.project_id, "system", "tasks.parallel", f"Running {keys} in parallel", workflow_id=wf_id
            )
        # Siblings finish (and save their results) even when one fails; then the most serious
        # outcome decides what happens to the workflow.
        results = await asyncio.gather(*(self._run_task(wf_id, t) for t in batch), return_exceptions=True)
        errors = [r for r in results if isinstance(r, BaseException)]
        if errors:
            raise most_serious(errors)
        return True

    def _batch(self, s: Session, wf: Workflow, runnable: list[Task]) -> list[str]:
        """Task ids to run now: independent tasks (the runnable list holds only tasks whose
        dependencies are done) on different agents, up to the workflow's `max_parallel_tasks`. A task
        relayed by hand (Manual Chat) always runs alone: only one manual reply is awaited at a time."""
        project = s.get(Project, wf.project_id)
        limit = max(1, int(self._limits(s, project, wf.id).get("max_parallel_tasks", 1)))
        chosen: list[str] = []
        agents: set[str | None] = set()
        for t in runnable:
            agent = s.get(Agent, t.assignee_id) if t.assignee_id else None
            manual = project.mode == "manual" or (
                agent is not None and effective_cli(agent.cli, agent.role) == "manual"
            )
            if manual:
                if not chosen:
                    return [t.id]
                continue
            if t.assignee_id in agents:
                continue
            chosen.append(t.id)
            agents.add(t.assignee_id)
            if len(chosen) >= limit:
                break
        return chosen

    async def _run_task(self, wf_id: str, task_id: str) -> bool:
        # Whether the coding CLI may run is decided live, like routing does; the gateway's cached flag is
        # only filled when someone opens its status, so it is empty right after a restart.
        with self.ctx.tx() as s:
            t = s.get(Task, task_id)
            a = s.get(Agent, t.assignee_id) if t.assignee_id else None
            cli = effective_cli(a.cli, a.role) if a else None
        cli_usable = (await self.ctx.gateway.usable(cli))[0] if cli in CODING_CLIS else False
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
                setup_error = None
                try:
                    coding, coding_note = self._coding_setup(s, wf, task, agent, cli_usable)
                except WorktreeError as e:
                    coding, coding_note = None, ""
                    setup_error = f"Could not create the task's worktree: {e}"
                prompt = self._task_prompt(s, wf, task, coding_note)
                meta = {
                    "goal": wf.goal,
                    "task_title": task.title,
                    "revision": wf.revision + (1 if task.feedback else 0),
                }
            project_id, agent_id = wf.project_id, agent.id
        if needs_output:
            try:
                if setup_error:
                    raise AgentCallFailed(setup_error)  # recorded as a failed task below
                while True:
                    visible, result, msg_id = await self._call(
                        project_id=project_id,
                        agent_id=agent_id,
                        purpose="code_task" if coding is not None else "execute_task",
                        prompt=prompt,
                        kind="task_output",
                        workflow_id=wf_id,
                        task_id=task_id,
                        meta=meta,
                        coding=coding,
                    )
                    assert isinstance(result, prompts.TaskResult)
                    if coding is not None:
                        await self._commit_code(wf_id, task_id)  # raises AgentCallFailed on a rejected change
                        await self._run_tests(wf_id, task_id)
                        break
                    state, next_prompt = self._start_experiments(wf_id, task_id, agent_id, result, visible, msg_id)
                    if state == "waiting":
                        return False  # the task waits for its jobs; they continue it when they end
                    if next_prompt is None:
                        next_prompt = self._run_reads(wf_id, task_id, agent_id, result, visible, msg_id)
                    if next_prompt is None:
                        break
                    prompt = next_prompt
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
                code = (task.output_data or {}).get("code")  # set by the code check; keep it
                task.output_data = {
                    **({"code": code} if code else {}),
                    "summary": result.summary,
                    "findings": [f.model_dump() for f in result.findings],
                    "open_questions": result.open_questions,
                    "tool_calls": [resolve_output_ref(c.model_dump(), visible) for c in result.tool_calls],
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
            if "previous_output" in (task.input or {}):
                task.input = {k: v for k, v in task.input.items() if k not in ("previous_output", "feedback_from")}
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

    def _run_reads(
        self, wf_id: str, task_id: str, agent_id: str, result: prompts.TaskResult, visible: str, msg_id: str
    ) -> str | None:
        """Run a reply's repository reads and return the prompt for the next round, or None when the
        reply is the task's answer. The results are saved on the task before the next call, so a
        restart (or a Manual Chat import) continues from the same round."""
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            task = s.get(Task, task_id)
            agent = s.get(Agent, agent_id)
            repo = self.ctx.repo(s, wf.project_id)
            done = list((task.input or {}).get("reads", []))
            if not result.reads or repo is None or len(done) >= READ_ROUNDS:
                return None  # an answer; reads without a repository or past the last round are ignored
            allow = self._read_permission(s, wf.project_id, task)
            calls = []
            for r in result.reads:
                call: dict[str, Any] = {"tool": r.tool, "args": r.args}
                try:
                    if allow is None:
                        raise ToolDenied("This task has no permission to read the repository.")
                    call["result"] = run_repo_read(r.tool, r.args, agent.tools or [], repo, allow)
                except ToolDenied as e:
                    call["error"] = str(e)
                calls.append(call)
            done.append({"round": len(done) + 1, "calls": calls, "notes": visible.strip()[:3000]})
            task.input = {**(task.input or {}), "reads": done}
            msg = s.get(Message, msg_id)
            if msg is not None:
                targets = ", ".join(str(c["args"].get("path") or c["args"].get("query") or "") for c in calls)
                msg.kind = "read_request"
                msg.content = visible.strip() or f"Reading: {targets}"
                self.ctx.emit(s, wf.project_id, "message.updated", serialize.message(msg))
            failed = sum("error" in c for c in calls)
            self.ctx.activity(
                s,
                wf.project_id,
                agent.handle,
                "repo.read",
                f"{task.key} read round {len(done)}: {len(calls)} request(s)"
                + (f", {failed} refused" if failed else ""),
                workflow_id=wf_id,
                task_id=task_id,
            )
            self.ctx.emit(s, wf.project_id, "task.updated", {"id": task_id})
            return self._task_prompt(s, wf, task)

    def _process_tool_calls(self, s: Session, wf: Workflow, task: Task, agent: Agent) -> str:
        data = copy.deepcopy(task.output_data or {})
        calls = data.get("tool_calls", [])
        ws = self.ctx.workspace(wf.project_id)
        ceil = permissions.ceiling(s.get(Project, wf.project_id).permissions)
        result = "done"
        for i, call in enumerate(calls):
            if call.get("state") != "proposed":
                continue
            decision = self.ctx.policy.evaluate(call.get("tool", ""), call.get("args", {}), agent.tools, ws, ceil)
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
                    call["result"] = self.ctx.tools.execute(call["tool"], call["args"], agent.tools, ws, ceil=ceil)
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
                a = self._request_approval(
                    s,
                    wf,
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
                    estimated_cost="No model cost; local file write",
                    payload={"tool": call["tool"], "args": args, "call_index": i, "preview": content[:4000]},
                    system_note=f"Approval needed: @{agent.handle} wants to run {call['tool']} on "
                    f"{args.get('path')}. The task is paused until you decide.",
                )
                call["state"] = "awaiting_approval"
                call["approval_id"] = a.id
                task.status = "waiting_approval"  # the workflow waits once nothing else can run
                self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf.id})
                result = "waiting"
                break
        task.output_data = data
        self.ctx.emit(s, wf.project_id, "task.updated", {"id": task.id})
        return result
