"""Phase handlers: plan, execute tasks, review, synthesize, report."""

from __future__ import annotations

import asyncio
import copy
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import permissions
from app.agents import effective_cli
from app.models import Agent, Job, Message, Project, Task, Workflow, utcnow
from app.orchestration import prompts
from app.orchestration.common import (
    AgentCallFailed,
    BudgetExceeded,
    Interrupted,
    ManualReplyRequired,
    WorkflowBlocked,
)
from app.orchestration.staffing import active_agents, check_proposals
from app.orchestration.text import (
    READ_ROUNDS,
    REPO_READS_CONTEXT_CHARS,
    REVIEW_CONTEXT_CHARS,
    SYNTHESIS_REVIEW_CHARS,
    TRUNCATION_NOTE,
    fit_sections,
    resolve_output_ref,
)
from app.providers.base import CodingRun
from app.services import commands, jobs, serialize, stage, worktree
from app.services.context import DEFAULT_LIMITS
from app.services.repo import RepoError, RepoView
from app.services.workspace import WorkspaceError
from app.services.worktree import WorktreeError
from app.tools import ToolDenied, run_repo_read

if TYPE_CHECKING:
    from app.services.context import AppContext


MAX_TEST_COMMANDS = 3
# The order in which parallel tasks' failures decide the workflow's fate: a pause or cancel by the
# human first, then a failed task, then limits, then a wait for a manual reply.
SEVERITY = (Interrupted, AgentCallFailed, BudgetExceeded, WorkflowBlocked, ManualReplyRequired)


def most_serious(errors: list[BaseException]) -> BaseException:
    for kind in SEVERITY:
        for e in errors:
            if isinstance(e, kind):
                return e
    return errors[0]


REVIEW_READ_ROUNDS = 3
PREVIOUS_OUTPUT_CHARS = 12_000  # a reworked task sees its previous attempt, up to this size


def _pytest_summary(log: str) -> str:
    """The final pytest line ('92 passed in 4.12s'), if the log has one."""
    for line in reversed(log.strip().splitlines()):
        if " passed" in line or " failed" in line or " error" in line:
            return line.strip(" =")
    return ""


TEST_LOG_REVIEW_CHARS = 2000


CODING_CLIS = {"codex_cli": "Codex CLI", "claude_code": "Claude Code"}


class PhasesMixin:
    ctx: AppContext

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
            repo_note = self._repo_for_planning(s, project_id)
        prompt = f"Goal from the human:\n{goal}\n\nProject memory:\n{memory}\n"
        if files:
            prompt += f"\nReferenced files:\n{files}\n"
        if repo_note:
            prompt += repo_note
        if revision:
            prompt += (
                f"\nThis is revision {revision}. The human requested changes:\n{feedback}\n"
                f"\nPrevious plan results:\n{previous}\n"
            )
        prompt += (
            "\nBreak the goal into tasks and assign each one to a teammate. After the tasks, the platform "
            "has every task reviewed by a teammate, then asks you for one recommendation for the human's "
            "decision and, once approved, the final report. Do not plan tasks for those steps, including "
            "tasks that review or check another task's output."
        )
        offer = await self._staffing_offer(project_id, wf_id)
        prompt += prompts.staffing_offer_text(offer)
        meta = {"goal": goal, "revision": revision, "feedback": feedback, "staffing": offer}
        _, plan, _ = await self._call(
            project_id=project_id, agent_id=manager.id, purpose="plan", prompt=prompt, kind="plan",
            workflow_id=wf_id, meta=meta,
        )  # fmt: skip
        assert isinstance(plan, prompts.Plan)
        with self.ctx.tx() as s:
            accepted, notes = check_proposals(s, project_id, plan.new_agents, offer)
            unknown = self._unknown_handles(s, project_id, plan, accepted)
        if unknown:
            # ADR 0010 section 5: ask once more, naming the handles; a second miss is re-assigned visibly.
            again = (
                f"{prompt}\n\nYour plan assigned tasks to {', '.join('@' + h for h in unknown)}, which is not a "
                "teammate" + (" or an accepted proposal" if offer.get("open") else "") + ". Reply with the full plan "
                "again, assigning every task to a teammate listed in your team"
                + (" or to a new agent you propose." if offer.get("open") else ".")
            )
            _, plan, _ = await self._call(
                project_id=project_id, agent_id=manager.id, purpose="plan", prompt=again, kind="plan",
                workflow_id=wf_id, meta={**meta, "unknown_handles": unknown},
            )  # fmt: skip
            assert isinstance(plan, prompts.Plan)
            with self.ctx.tx() as s:
                accepted, notes = check_proposals(s, project_id, plan.new_agents, offer)
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            manager = self._manager(s, project_id)
            for n in notes:
                self._note(s, wf, n)
            dropped = {str(p.get("handle", "")).lstrip("@") for p in plan.new_agents if isinstance(p, dict)} - {
                p["handle"] for p in accepted
            }
            if accepted and not offer.get("auto"):
                self._ask_staffing(s, wf, plan, accepted, manager)
                return False
            made = self._create_staffed(s, wf, accepted, manager.handle) if accepted else []
            if made:
                self._note(
                    s,
                    wf,
                    "Automatic staffing is on: added " + ", ".join(f"@{x.handle}" for x in made) + " for this "
                    "workflow. Keep one to make it permanent.",
                    "staffing.added",
                )
            self._create_tasks(s, wf, plan, manager, dropped)
        return True

    def _unknown_handles(
        self, s: Session, project_id: str, plan: prompts.Plan, accepted: list[dict[str, Any]]
    ) -> list[str]:
        known = {a.handle for a in active_agents(s, project_id)} | {p["handle"] for p in accepted}
        out = []
        for t in plan.tasks:
            h = t.assignee.strip().lstrip("@").lower()
            if h not in known and h not in out:
                out.append(h or "?")
        return out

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

    def _apply_grants(self, s: Session, wf: Workflow, task: Task, pt: prompts.PlannedTask, manager: Agent) -> None:
        """Decide the manager's permission requests for a new task against the human's ceiling.
        Code decides: granted, pending the human's approval, or refused. Never the prompt."""
        project = s.get(Project, wf.project_id)
        ceil = permissions.ceiling(project.permissions)
        grants = permissions.default_grants(ceil, bool(project.repo_path))
        if any(r.capability == "repo.read" for r in pt.permissions):
            grants = [g for g in grants if g["capability"] != "repo.read"]  # the manager narrows the default
        for req in pt.permissions:
            for verdict, scope, why in permissions.split_request(ceil, req.capability, req.scope):
                grants.append(self._grant_for(s, wf, task, manager, req, verdict, scope, why, len(grants)))
        task.grants = grants
        if any(g["status"] == "pending" for g in grants):
            task.input = {**(task.input or {}), "status_before_grants": task.status}
            task.status = "waiting_approval"
            self._system_message(
                s,
                wf.project_id,
                f"Approval needed: permissions requested for {task.key}. The task waits until you decide.",
                wf.id,
            )

    def _grant_for(
        self,
        s: Session,
        wf: Workflow,
        task: Task,
        manager: Agent,
        req: prompts.PermissionRequest,
        verdict: str,
        scope: list[str],
        why: str,
        index: int,
    ) -> dict[str, Any]:
        """One grant record for (part of) a request; an approval when the human must decide."""
        grant: dict[str, Any] = {
            "capability": req.capability,
            "scope": scope,
            "source": "manager",
            "reason": req.reason[:500],
            "decision": why,
            "status": {"grant": "granted", "ask": "pending", "refuse": "refused"}[verdict],
        }
        if verdict == "ask":
            a = self._request_approval(
                s,
                wf,
                task_id=task.id,
                agent_id=manager.id,
                kind="grant",
                title=f"{task.key}: {req.capability} → {', '.join(scope) or '(whole scope)'}",
                proposed_action=(
                    f"@{manager.handle} asks to give task {task.key} '{task.title}' the permission "
                    f"`{req.capability}` for {', '.join(scope) or 'the ceiling scope'}."
                ),
                reason=req.reason or why,
                alternatives=[
                    "Reject: the task runs without these paths (any part inside the ceiling stays granted)",
                    "Raise the ceiling in Settings to delegate this kind of request in future",
                ],
                expected_outcome=why,
                risk=why,
                risk_level="low" if req.capability == "repo.read" else "high",
                estimated_cost="No model cost",
                payload={"grant_index": index, "capability": req.capability, "scope": scope},
            )
            grant["approval_id"] = a.id
        elif verdict == "refuse":
            self.ctx.activity(
                s,
                wf.project_id,
                "system",
                "grant.refused",
                f"Refused {req.capability} for {task.key}: {why}",
                workflow_id=wf.id,
                task_id=task.id,
            )
        return grant

    def _repo_for_planning(self, s: Session, project_id: str) -> str:
        """Top-level listing and the README's opening, so the plan can name real files."""
        project = s.get(Project, project_id)
        in_place = project.placement == "folder"
        repo = self.ctx.repo(s, project_id)
        if repo is None:
            return self._folder_for_planning(project) if in_place else ""
        ceil = permissions.ceiling(project.permissions)
        read = ceil["repo.read"]
        rule = {
            "delegate": f"every task may read {read['scope']} by default; to narrow a task, request "
            "repo.read with a smaller scope, and anything beyond the ceiling goes to the human",
            "ask": "each task that needs to read must request repo.read, and the human approves each request",
            "off": "reading is switched off for this project",
        }[read["level"]]
        write = ceil["repo.write"]
        write_rule = {
            "delegate": f"granted within {write['scope']}; anything beyond goes to the human",
            "ask": "each request goes to the human",
            "off": "switched off for this project",
        }[write["level"]]
        out = (
            f"\nPermission ceiling for repo.read: {read['level']} ({rule}).\nrepo.write (change code): "
            f"{write['level']} ({write_rule}). A task that must change code requests repo.write with exact "
            "path patterns, and must be assigned to a teammate on Codex CLI or Claude Code (Claude Code cannot run "
            "commands, so give it tests.run as well); "
            + (
                "the project works in the owner's folder in place: checked changes are written straight into it.\n"
                if in_place
                else "the code is written in an isolated branch that the human reviews and merges.\n"
            )
        )
        test_names = sorted((s.get(Project, project_id).repo_settings or {}).get("test_commands") or {})
        tests = ceil["tests.run"]
        if test_names and tests["level"] != "off":
            out += (
                f"tests.run: {tests['level']} (scope {tests['scope']}). A coding task may request tests.run with "
                f"command names from: {', '.join(test_names)}. After its code is committed, Coralfish runs them in "
                "a sandbox and the reviewer sees the real result.\n"
            )
        experiments = (s.get(Project, project_id).repo_settings or {}).get("experiment_commands") or {}
        exp = ceil["experiment.run"]
        if experiments and exp["level"] != "off":
            listing = "; ".join(f"{n}: {commands.describe(a)}" for n, a in sorted(experiments.items()))
            out += (
                f"experiment.run: {exp['level']} (scope {exp['scope']}"
                + ("; the human approves each run" if exp["level"] == "ask" else "")
                + f"). Experiments the human named: {listing}. A task that runs experiments requests "
                "experiment.run with command names; it must not also change code. To test new code, make it "
                "depend on the coding task: its runs use that task's branch.\n"
            )
        out += "Network access is not available.\n"

        out += (
            f"\nAttached repository '{repo.name}' (read-only). Each task's agent can read its files, so "
            f"name the files a task should start from.\nEvery readable file, with its size:\n"
            f"{prompts.untrusted(repo.name + '/', repo.tree())}\n"
        )
        readme = next((f for f in repo.files() if f.lower() in ("readme.md", "readme.rst", "readme.txt")), None)
        if readme:
            try:
                text, truncated = repo.read_text(readme, max_bytes=8_000)
                out += f"\n{prompts.untrusted(readme, text + (' [truncated]' if truncated else ''))}\n"
            except RepoError:
                pass
        return out

    def _folder_for_planning(self, project: Project) -> str:
        """An in-place project without git: its files and the write rule, so the plan can name real files."""
        write = permissions.ceiling(project.permissions)["repo.write"]
        try:
            entries = [e for e in self.ctx.workspace(project.id).list() if e.type == "file"]
        except WorkspaceError:
            return ""
        listing = "\n".join(f"{e.path} ({e.size} bytes)" for e in entries[:400])
        if len(entries) > 400:
            listing += f"\n[{len(entries) - 400} more files not shown]"
        name = Path(project.folder_path).name
        return (
            f"\nThis project works in place in the owner's folder '{name}': files agents write land there as they "
            f"are. Writes are {write['level']} (scope {write['scope']}); outside a delegated scope the human "
            "approves each write. A task that must change code requests repo.write with exact path patterns and "
            "must be assigned to a teammate on Codex CLI or Claude Code; its checked changes are written straight "
            "into the folder.\nFiles in the folder:\n"
            f"{prompts.untrusted(name + '/', listing or '(empty)')}\n"
        )

    def _coding_setup(
        self, s: Session, wf: Workflow, task: Task, agent: Agent, cli_usable: bool
    ) -> tuple[CodingRun | None, str]:
        """For a task with a repo.write grant: create (or reuse) its worktree and describe the rules.
        Returns (coding run, prompt note). Without a usable setup the task runs as a text task and
        the note says why."""
        project = s.get(Project, wf.project_id)
        allow = permissions.path_checker(task.grants, permissions.ceiling(project.permissions), "repo.write")
        if allow is None:
            return None, ""
        scope = [
            p
            for g in task.grants or []
            if g["capability"] == "repo.write" and g["status"] == "granted"
            for p in g["scope"]
        ]
        problems = []
        in_place = project.placement == "folder"
        if not project.repo_path and not in_place:
            problems.append("no repository is attached")
        cli = effective_cli(agent.cli, agent.role)
        if cli not in CODING_CLIS:
            problems.append(f"@{agent.handle} does not run on a coding CLI (Codex CLI or Claude Code)")
        if project.mode != "subscription":
            problems.append("the project is not in Subscription mode")
        elif cli in CODING_CLIS and not cli_usable:
            problems.append(f"{CODING_CLIS[cli]} is not enabled in the Agent Gateway")
        if problems:
            note = "\nThis task may not change code here: " + "; ".join(problems) + ". Describe the changes instead."
            return None, note
        code = dict((task.input or {}).get("code") or {})
        if in_place:  # a fresh copy of the folder for every run, so the agent sees its current state
            branch = worktree.branch_name(wf.id, task.key)
            where = self.ctx.settings.data_dir / "stages" / project.id / branch.split("/", 1)[1]
            code = stage.create(Path(project.folder_path), where, branch)
            task.input = {**(task.input or {}), "code": code}
            self.ctx.activity(
                s,
                wf.project_id,
                "system",
                "stage.created",
                f"{task.key}: working copy of {Path(project.folder_path).name} for the coding agent",
                workflow_id=wf.id,
                task_id=task.id,
            )
        elif not code:
            base_dir = self.ctx.settings.data_dir / "worktrees" / project.id
            code = worktree.create(Path(project.repo_path), base_dir, worktree.branch_name(wf.id, task.key))
            task.input = {**(task.input or {}), "code": code}
            self.ctx.activity(
                s,
                wf.project_id,
                "system",
                "worktree.created",
                f"{task.key}: worktree on branch {code['branch']} from {code['base'][:10]}",
                workflow_id=wf.id,
                task_id=task.id,
            )
        rs = project.repo_settings or {}
        private_tmp = Path(code["worktree"] + ".tmp")
        private_tmp.mkdir(parents=True, exist_ok=True)
        prefixes = list(rs.get("prefixes") or [])
        run = CodingRun(
            worktree=code["worktree"],
            readable=prefixes,
            private_tmp=str(private_tmp),
            path=[f"{p}/bin" for p in prefixes] + ["/usr/bin", "/bin"],
            pythonpath=[str(Path(code["worktree"]) / x) for x in rs.get("pythonpath") or []],
        )
        python = rs.get("python")
        if cli == "claude_code":  # file tools only: it cannot run anything (ADR 0008 step 5)
            test_line = (
                "You have file tools only (read, search, edit, write) and cannot run commands or tests: "
                "check your change by reading the code, and leave tests_run empty."
            )
        elif python:
            test_line = (
                f"Run Python with `{python}` (for tests, `{python} -m pytest -q`); PYTHONPATH already points at "
                "the worktree's code."
            )
        else:
            test_line = (
                "No interpreter is configured for this repository, so you cannot run code: say what should be tested."
            )
        if in_place:
            note = (
                f"\nYou are a coding agent working on a copy of the owner's folder '{Path(project.folder_path).name}'. "
                f"Your working folder is that copy. Edit only files matching: {', '.join(scope)}. Any other change "
                f"is discarded and fails the task. {test_line} There is no network and nothing outside the copy "
                "can be read; do not use git. After checking your changes, the platform writes them into the "
                "owner's folder. When you are done, describe what you changed and end with the JSON block of this "
                "reply."
            )
        else:
            note = (
                f"\nYou are a coding agent in a git worktree of '{Path(project.repo_path).name}' on branch "
                f"`{code['branch']}`. Your working folder is that worktree. Edit only files matching: "
                f"{', '.join(scope)}. Any other change is discarded and fails the task. {test_line} There is no "
                "network, nothing outside the worktree can be read, and git does not work here: do not commit, the "
                "platform commits your changes after checking them. When you are done, describe what you changed "
                "and end with the JSON block of this reply."
            )
        names = self._test_commands(project, task)
        if names:
            note += (
                f" After you finish, Coralfish runs these test commands on your branch and shows the reviewer "
                f"the real result: {', '.join(names)}."
            )
        return run, note

    @staticmethod
    def _test_commands(project: Project, task: Task) -> list[str]:
        """Names of the configured test commands this task may run now (tests.run grant, checked
        against the current ceiling)."""
        configured = (project.repo_settings or {}).get("test_commands") or {}
        allow = permissions.path_checker(task.grants, permissions.ceiling(project.permissions), "tests.run")
        if allow is None:
            return []
        return [n for n in sorted(configured) if allow(n)][:MAX_TEST_COMMANDS]

    async def _run_tests(self, wf_id: str, task_id: str) -> None:
        """Run the task's granted test commands on its committed worktree, in the job sandbox. The
        results are observed by the platform, not reported by the agent. Failing tests do not fail the
        task: the reviewer judges them."""
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            task = s.get(Task, task_id)
            project = s.get(Project, wf.project_id)
            names = self._test_commands(project, task)
            if not names:
                return
            rs = project.repo_settings or {}
            code = dict((task.output_data or {}).get("code") or {})
            wt = Path(code["worktree"])
            base = jobs.JobSpec.from_repo_settings(rs, argv=[], cwd=wt, out_dir=wt)
            commands = {n: list(rs["test_commands"][n]) for n in names}
            python = rs.get("python")
            out_root = self.ctx.settings.data_dir / "jobs" / project.id / wf_id
            label = f"{task.key}-r{wf.revision}"
            project_id = project.id
        ok, why = jobs.available()
        results = []
        for name, argv in commands.items():
            entry: dict[str, Any] = {"command": name, "argv": argv}
            if argv[0] == "{python}":
                if not python:
                    results.append({**entry, "status": "error", "log_tail": "No interpreter is configured."})
                    continue
                argv = [python, *argv[1:]]
            if not ok:
                results.append({**entry, "status": "unavailable", "log_tail": why})
                continue
            spec = copy.copy(base)
            spec.argv, spec.out_dir = argv, out_root / f"{label}-{name}"
            cancel = threading.Event()
            try:
                result = await asyncio.to_thread(jobs.run, spec, cancel)
            except asyncio.CancelledError:
                cancel.set()  # the worker thread kills the job within a poll interval
                raise
            except jobs.JobError as e:
                results.append({**entry, "status": "error", "log_tail": str(e)})
                continue
            results.append({**entry, **result.as_dict()})
        with self.ctx.tx() as s:
            task = s.get(Task, task_id)
            data = dict(task.output_data or {})
            data["code"] = {**(data.get("code") or {}), "tests": results}
            task.output_data = data
            summary = ", ".join(f"{r['command']}: {r['status']}" for r in results)
            self.ctx.activity(
                s,
                project_id,
                "system",
                "tests.run",
                f"{task.key} tests on its branch: {summary}",
                workflow_id=wf_id,
                task_id=task_id,
                data={"tests": [{k: v for k, v in r.items() if k != "log_tail"} for r in results]},
            )
            self.ctx.emit(s, project_id, "task.updated", {"id": task_id})

    async def _commit_code(self, wf_id: str, task_id: str) -> None:
        """Check the worktree outside the sandbox and commit allowed changes (off the event loop)."""
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            task = s.get(Task, task_id)
            project = s.get(Project, wf.project_id)
            allow = permissions.path_checker(task.grants, permissions.ceiling(project.permissions), "repo.write")
            code = dict((task.input or {}).get("code") or {})
            wt = Path(code["worktree"])
            msg = f"Coralfish {wf_id} {task.key}: {task.title}"[:200]
            ws = self.ctx.workspace(project.id) if code.get("stage") else None

        def _git_check() -> tuple[dict[str, Any], str]:
            res = worktree.check_and_commit(wt, allow, msg)
            stat, _ = worktree.diff(wt, code["base"])
            head = worktree.git(wt, "rev-parse", "HEAD").strip()
            committed = worktree.git(wt, "diff", "--name-only", f"{code['base']}..HEAD").split()
            res = {**res, "commit": res["commit"] or (head if head != code["base"] else None)}
            res["files"] = list(dict.fromkeys([*res["files"], *committed]))
            return res, stat

        result, stat = await asyncio.to_thread(_git_check)
        if ws is not None and result["files"]:
            result |= await asyncio.to_thread(stage.apply, wt, code["base"], result["files"], ws)
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            task = s.get(Task, task_id)
            code.update(result, diffstat=stat)
            task.output_data = {**(task.output_data or {}), "code": code}
            if ws is not None:
                summary = f"{task.key}: {len(result.get('applied', []))} file(s) written to your folder"
                if result.get("conflicts"):
                    summary += f", {len(result['conflicts'])} left out (changed meanwhile)"
                self.ctx.emit(s, wf.project_id, "files.updated", {})
            else:
                summary = f"{task.key}: {len(result['files'])} file(s) committed on {code['branch']}"
            if result["rejected"]:
                summary += f", {len(result['rejected'])} change(s) discarded"
            self.ctx.activity(
                s,
                wf.project_id,
                "system",
                "code.checked",
                summary,
                workflow_id=wf_id,
                task_id=task_id,
                data={
                    "rejected": result["rejected"],
                    "files": result["files"],
                    **({"conflicts": result.get("conflicts", [])} if ws is not None else {}),
                },
            )
            self.ctx.emit(s, wf.project_id, "task.updated", {"id": task_id})
            rejected = result["rejected"]
            changed = bool(result["files"])
        if rejected:
            listing = "; ".join(f"{r['path']} ({r['reason']})" for r in rejected[:10])
            raise AgentCallFailed(f"Code check failed, discarded: {listing}. Allowed changes stay on the branch.")
        if not changed:
            raise AgentCallFailed("The coding agent finished without changing any file in its worktree.")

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

    async def _review(self, wf_id: str) -> bool:
        """Peer review in which nobody reviews their own work: the reviewer takes everyone else's tasks,
        and the reviewer's own tasks go to a teammate, preferably on another vendor's CLI. One call per
        reviewer; a review already recorded for this revision is not repeated when the phase re-runs
        (e.g. after a Manual Chat reply). After an automatic rework round only the redone tasks are
        reviewed again; a "revise" verdict starts the next round (`_start_rework`)."""
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            project_id, revision, round_ = wf.project_id, wf.revision, wf.review_round
            primary = self._by_role(s, project_id, "reviewer") or self._manager(s, project_id)
            tasks = self._current_tasks(s, wf)
            if round_:
                tasks = [t for t in tasks if (t.input or {}).get("rework_round") == round_]
            groups = review_assignments(tasks, self._agents(s, project_id), primary)
            done = {
                tuple((m.data or {}).get("review_of", {}).get("task_keys", []))
                for m in self._reviews(s, wf_id, revision, round_)
            }
            calls = []
            for reviewer, group in groups:
                keys = tuple(t.key for t in group)
                if keys in done:
                    continue
                sections = []
                for t in group:
                    header = f"### {t.key} {t.title}"
                    if t.acceptance_criteria:
                        header += "\nAcceptance criteria:\n" + "\n".join(f"- {c}" for c in t.acceptance_criteria)
                    sections.append((header + "\nOutput:", (t.output or "") + self._diff_for_review(t)))
                own = any(t.assignee_id == reviewer.id for t in group)
                note = (
                    " You wrote some of these outputs yourself because no other teammate is available: be "
                    "especially critical of them."
                    if own
                    else ""
                )
                prompt = (
                    f"Goal: {wf.goal}\n\nReview your teammates' task outputs below. Check correctness, "
                    f"unsupported claims and gaps against each task's acceptance criteria.{note}{TRUNCATION_NOTE}"
                    f"\n\n{fit_sections(sections, REVIEW_CONTEXT_CHARS)}{self._observed(s, tasks)}"
                    f"{self._review_read_offer(s, wf, tasks)}"
                )
                meta = {"task_titles": [t.title for t in group], "goal": wf.goal}
                calls.append((reviewer.id, keys, prompt, meta))
        for reviewer_id, keys, prompt, meta in calls:
            rounds: list[dict[str, Any]] = []
            current = prompt
            while True:
                visible, review, msg_id = await self._call(
                    project_id=project_id,
                    agent_id=reviewer_id,
                    purpose="review",
                    prompt=current,
                    kind="review",
                    workflow_id=wf_id,
                    meta=meta,
                )
                # A reviewer may check claims against the code, for a few rounds (kept in memory: a
                # restart repeats this review from its first round).
                if not getattr(review, "reads", None) or len(rounds) >= REVIEW_READ_ROUNDS:
                    break
                rounds.append(self._review_read_round(wf_id, reviewer_id, review, visible, msg_id, len(rounds) + 1))
                current = prompt + self._review_read_results(rounds)
            if not isinstance(review, prompts.Review):
                review = prompts.Review()  # no structured verdict: treated as accept
            revise = []
            if review.verdict.strip().lower() == "revise":
                revise = [k for k in review.revise if k in keys] or list(keys)
            with self.ctx.tx() as s:
                msg = s.get(Message, msg_id)
                msg.data = {
                    **(msg.data or {}),
                    "review_of": {
                        "revision": revision,
                        "round": round_,
                        "task_keys": list(keys),
                        "revise": revise,
                        "issues": [str(i)[:2000] for i in review.issues[:30]],
                    },
                }
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            if not self._start_rework(s, wf):
                wf.phase = "synthesizing"
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf_id})
        return True

    def _start_rework(self, s: Session, wf: Workflow) -> bool:
        """Send the tasks the reviewers rejected back to their authors with the review issues, without
        the human, for at most limits["max_review_rounds"] rounds. True when a round started."""
        asks: dict[str, list[tuple[str, list[str]]]] = {}
        handles = {a.id: a.handle for a in self._agents(s, wf.project_id, include_disabled=True)}
        for m in self._reviews(s, wf.id, wf.revision, wf.review_round):
            ro = (m.data or {}).get("review_of", {})
            for key in ro.get("revise") or []:
                asks.setdefault(key, []).append((handles.get(m.agent_id or "", "reviewer"), ro.get("issues") or []))
        if not asks:
            return False
        limit = int(wf.limits.get("max_review_rounds", DEFAULT_LIMITS["max_review_rounds"]))
        tasks = {t.key: t for t in self._current_tasks(s, wf)}
        targets = [tasks[k] for k in asks if k in tasks]
        if not targets:
            return False
        keys = ", ".join(t.key for t in targets)
        if wf.review_round >= limit:
            self._system_message(
                s,
                wf.project_id,
                f"Reviewers still ask for changes to {keys}. The limit of {limit} automatic rework round(s) is "
                "reached, so the open issues go to your decision.",
                wf.id,
            )
            return False
        wf.review_round += 1
        for t in targets:
            lines = []
            for handle, issues in asks[t.key]:
                own = [i for i in issues if t.key in i] or issues
                lines.append(f"Reviewer @{handle}:\n" + ("\n".join(f"- {i}" for i in own) or "- (no details given)"))
            inp = {k: v for k, v in (t.input or {}).items() if k != "reads"}  # fresh read rounds
            inp |= {
                "rework_round": wf.review_round,
                "feedback_from": "review",
                "previous_output": (t.output or "")[:PREVIOUS_OUTPUT_CHARS],
            }
            t.input = inp
            t.feedback = f"Peer review (automatic rework round {wf.review_round} of {limit}):\n" + "\n".join(lines)
            t.output = None
            t.output_data = {}
            t.status = "pending"
            self.ctx.emit(s, wf.project_id, "task.updated", {"id": t.id})
        self.ctx.activity(
            s,
            wf.project_id,
            "system",
            "review.rework",
            f"Reviewers asked for changes to {keys}: redone automatically (round {wf.review_round} of {limit})",
            workflow_id=wf.id,
        )
        self._system_message(
            s,
            wf.project_id,
            f"Reviewers asked for changes to {keys}. The authors redo them now (automatic round "
            f"{wf.review_round} of {limit}); you decide once the review passes or the rounds run out.",
            wf.id,
        )
        wf.phase = "executing"
        return True

    def _observed(self, s: Session, tasks: list[Task]) -> str:
        """What Coralfish itself saw happen for these tasks: committed code, tests and experiment runs."""
        jobs_by_task: dict[str | None, list[Job]] = {}
        if tasks:
            for j in s.scalars(select(Job).where(Job.task_id.in_([t.id for t in tasks])).order_by(Job.created_at)):
                jobs_by_task.setdefault(j.task_id, []).append(j)
        lines = []
        for t in tasks:
            code = (t.output_data or {}).get("code") or {}
            if code.get("branch"):
                commit = f"commit {code['commit'][:10]}" if code.get("commit") else "no commit"
                files = ", ".join(code.get("files") or []) or "no files"
                lines.append(f"- {t.key}: code on branch {code['branch']} ({commit}): {files}")
                if code.get("rejected"):
                    lines.append(f"  - discarded by the code check: {', '.join(r['path'] for r in code['rejected'])}")
                for x in code.get("tests") or []:
                    detail = (
                        f"exit code {x['exit_code']}" if x.get("exit_code") is not None else x.get("log_tail", "")[:200]
                    )
                    summary = _pytest_summary(x.get("log_tail") or "")
                    lines.append(
                        f"  - tests `{x['command']}` run by Coralfish on that branch: {x['status']} ({detail})"
                        + (f", {summary}" if summary else "")
                    )
            for j in jobs_by_task.get(t.id, ()):
                args = ", ".join(f"{k}={v}" for k, v in (j.args or {}).items())
                outcome = j.status + (f", exit code {j.exit_code}" if j.exit_code is not None else "")
                if j.duration_s is not None:
                    outcome += f", {j.duration_s:.0f} s"
                lines.append(f"- {t.key}: run {j.id} `{j.command}` ({args}) on {j.branch or 'HEAD'}: {outcome}")
        if not lines:
            return ""
        return (
            "\n\nObserved by Coralfish (platform records, not agent claims; trust these over any agent's "
            "statement about what was or was not run):\n" + "\n".join(lines)
        )

    def _review_sources(self, s: Session, wf: Workflow) -> tuple[dict[str, RepoView], Any]:
        project = s.get(Project, wf.project_id)
        allow = permissions.path_checker(None, permissions.ceiling(project.permissions), "repo.read")
        repo = self.ctx.repo(s, wf.project_id)
        if allow is None or repo is None:
            return {}, None
        sources: dict[str, RepoView] = {"": repo}
        for t in self._current_tasks(s, wf):
            code = (t.output_data or {}).get("code") or {}
            if code.get("commit") and Path(code["worktree"]).is_dir():
                sources[t.key] = self.ctx.repo_for_path(code["worktree"])
        return sources, allow

    def _review_read_offer(self, s: Session, wf: Workflow, tasks: list[Task]) -> str:
        sources, allow = self._review_sources(s, wf)
        if not sources:
            return ""
        branches = [k for k in sources if k]
        where = (
            f' Add "task": "<key>" to the args to read a coding task\'s branch ({", ".join(branches)}) instead '
            "of the repository's committed HEAD."
            if branches
            else ""
        )
        repo = sources[""]
        return (
            f"\n\nYou may check claims against the code before your verdict: request up to {REVIEW_READ_ROUNDS} "
            "round(s) of 'reads' (repo.read_file, repo.search, repo.list), up to 10 per round."
            + where
            + f" Folders of '{repo.name}':\n"
            + prompts.untrusted(f"{repo.name}/", repo.folders(allow=allow))
        )

    def _review_read_round(
        self, wf_id: str, reviewer_id: str, review: Any, visible: str, msg_id: str, n: int
    ) -> dict[str, Any]:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            agent = s.get(Agent, reviewer_id)
            sources, allow = self._review_sources(s, wf)
            calls = []
            for r in review.reads[:10]:
                args = dict(r.args or {})
                key = str(args.pop("task", "") or "")
                call: dict[str, Any] = {"tool": r.tool, "args": {**args, **({"task": key} if key else {})}}
                try:
                    if not sources:
                        raise ToolDenied("Reviewers may not read the repository in this project.")
                    if key not in sources:
                        raise ToolDenied(f"No branch to read for task '{key}'.")
                    call["result"] = run_repo_read(r.tool, args, agent.tools or [], sources[key], allow)
                except ToolDenied as e:
                    call["error"] = str(e)
                calls.append(call)
            msg = s.get(Message, msg_id)
            if msg is not None:
                msg.kind = "read_request"
                msg.content = visible.strip() or "Checking the code."
                self.ctx.emit(s, wf.project_id, "message.updated", serialize.message(msg))
            self.ctx.activity(
                s,
                wf.project_id,
                agent.handle,
                "repo.read",
                f"Review read round {n}: {len(calls)} request(s)",
                workflow_id=wf_id,
            )
            return {"round": n, "calls": calls, "notes": visible.strip()[:2000]}

    @staticmethod
    def _review_read_results(rounds: list[dict[str, Any]]) -> str:
        sections = []
        for r in rounds:
            if r.get("notes"):
                sections.append((f"### Round {r['round']}: your notes", r["notes"]))
            for c in r["calls"]:
                target = c["args"].get("path") or c["args"].get("query") or ""
                where = f" on {c['args']['task']}'s branch" if c["args"].get("task") else ""
                label = f"{c['tool']} {target}{where}"
                body = c.get("result") if "result" in c else f"[refused: {c.get('error')}]"
                sections.append((f"### Round {r['round']}: {label}", prompts.untrusted(label, body or "")))
        left = REVIEW_READ_ROUNDS - len(rounds)
        tail = (
            f"\n\nYou may request {left} more read round(s), or give your verdict now."
            if left > 0
            else "\n\nNo read rounds left: give your verdict now and leave 'reads' empty."
        )
        return (
            f"\n\nResults of your reads:{TRUNCATION_NOTE}\n" + fit_sections(sections, REPO_READS_CONTEXT_CHARS) + tail
        )

    def _code_section(self, s: Session, wf: Workflow) -> str:
        """Written by the platform, not the model: where each task's code is and how to inspect it."""
        rows = []
        for t in self._current_tasks(s, wf):
            code = (t.output_data or {}).get("code") or {}
            if code.get("branch"):
                files = ", ".join(f"`{f}`" for f in code.get("files") or []) or "none"
                rows.append(
                    f"- **{t.key}** on branch `{code['branch']}` (from `{code['base'][:10]}`): {files}"
                    + (f"; discarded: {len(code['rejected'])}" if code.get("rejected") else "")
                    + (
                        "; tests run by Coralfish: "
                        + ", ".join(f"`{x['command']}` {x['status']}" for x in code["tests"])
                        if code.get("tests")
                        else ""
                    )
                )
        if not rows:
            return ""
        project = s.get(Project, wf.project_id)
        return (
            "\n\n## Code changes (added by Coralfish)\n\n" + "\n".join(rows) + "\n\nInspect a branch in the "
            f"repository with `git -C {project.repo_path} diff <base>..<branch>`. Merging is up to you. "
            "To remove a worktree and its branch: `git worktree remove <path>` and `git branch -D <branch>`.\n"
        )

    @staticmethod
    def _diff_for_review(t: Task) -> str:
        """The committed code of a coding task, so the reviewer judges the change, not its description."""
        code = (t.output_data or {}).get("code") or {}
        if not code.get("commit"):
            return ""
        try:
            stat, text = worktree.diff(code["worktree"], code["base"])
        except WorktreeError as e:
            return f"\n\n[Code on branch {code.get('branch')} could not be read: {e}]"
        out = f"\n\nCode committed on branch `{code['branch']}`:\n{stat}\n\n```diff\n{text}\n```"
        return out + PhasesMixin._tests_for_review(code.get("tests"))

    @staticmethod
    def _tests_for_review(tests: list[dict[str, Any]] | None) -> str:
        """Test results observed by Coralfish, so the reviewer can check the agent's own claims."""
        if not tests:
            return ""
        parts = ["\n\nTests run by Coralfish on this branch (observed, not reported by the agent):"]
        for t in tests:
            head = f"- `{t['command']}`: {t['status']}"
            if t.get("exit_code") is not None:
                head += f" (exit code {t['exit_code']}, {t.get('duration_s', 0)} s)"
            parts.append(head)
            tail = (t.get("log_tail") or "")[-TEST_LOG_REVIEW_CHARS:]
            if tail.strip():
                parts.append(prompts.untrusted(f"output of {t['command']} (last lines)", tail))
        return "\n".join(parts)

    @staticmethod
    def _reviews(s: Session, wf_id: str, revision: int, round_: int | None = None) -> list[Message]:
        """Completed reviews of this revision (and of one rework round, when given), oldest first."""
        msgs = s.scalars(
            select(Message)
            .where(Message.workflow_id == wf_id, Message.kind == "review", Message.status == "complete")
            .order_by(Message.created_at)
        ).all()
        out = [m for m in msgs if (m.data or {}).get("review_of", {}).get("revision") == revision]
        if round_ is not None:
            out = [m for m in out if m.data["review_of"].get("round", 0) == round_]
        return out

    async def _synthesize(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            manager = self._manager(s, wf.project_id)
            tasks = self._current_tasks(s, wf)
            handles = {a.id: a.handle for a in self._agents(s, wf.project_id, include_disabled=True)}
            reviews = [
                (
                    f"Review by @{handles.get(m.agent_id or '', 'unknown')} of "
                    f"{', '.join(m.data['review_of']['task_keys'])}"
                    + (f" (after rework round {r})" if (r := m.data["review_of"].get("round", 0)) else "")
                    + ":",
                    m.content,
                )
                for m in reversed(self._reviews(s, wf_id, wf.revision))  # the latest first, if space runs out
            ]
            if not reviews:  # a review recorded before reviews were tagged with their revision
                legacy = s.scalars(
                    select(Message)
                    .where(Message.workflow_id == wf_id, Message.kind == "review")
                    .order_by(Message.created_at.desc())
                ).first()
                reviews = [("", legacy.content)] if legacy else []
            summaries = "\n".join(f"- {t.key} {t.title}: {(t.output_data or {}).get('summary', '')}" for t in tasks)
            prompt = (
                f"Goal: {wf.goal}\n\nTask results:\n{summaries}{self._observed(s, tasks)}\n\nPeer review:\n"
                f"{fit_sections(reviews or [('', '(none)')], SYNTHESIS_REVIEW_CHARS)}\n\n"
                "Synthesise one recommendation for the human to approve. Where a review says something was not "
                "run or not verified, check it against the platform records above."
                + (
                    f" The tasks went through {wf.review_round} automatic rework round(s); the latest review of "
                    "each task counts, and say plainly which issues are still open."
                    if wf.review_round
                    else ""
                )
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
            wf.phase, wf.status = "awaiting_decision", "waiting_approval"
            self._request_approval(
                s,
                wf,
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
                system_note=f"Approval needed: '{proposal.title}'. The workflow is paused "
                "until you approve, reject or request changes.",
            )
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
                + self._observed(s, tasks)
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
            visible += self._code_section(s, wf)
            path = ws.write_record("reports", f"report-{wf_id}-r{wf.revision}.md", visible)
            wf.report_path = path
            wf.status = "completed"
            wf.phase = "done"
            wf.completed_at = utcnow()
            self._system_message(s, project_id, f"Workflow completed. Report saved to `{path}`.", wf_id)
            self._retire_temporary(s, wf)
            self.ctx.activity(
                s, project_id, "system", "workflow.completed", f"Report saved to {path}", workflow_id=wf_id
            )
            self.ctx.emit(s, project_id, "files.updated", {})
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf_id})
        return False


def review_assignments(tasks: list[Task], agents: list[Agent], primary: Agent) -> list[tuple[Agent, list[Task]]]:
    """Who reviews which task. `primary` reviews every task it did not write. Its own tasks go to the
    teammate most independent of their author: another vendor's CLI first, then the manager, then team
    order. With no other enabled agent the primary reviews its own work (the prompt says so)."""
    by_id = {a.id: a for a in agents}
    groups: dict[str, list[Task]] = {}
    for t in tasks:
        reviewer = primary
        if t.assignee_id == primary.id:
            author_cli = effective_cli(primary.cli, primary.role)
            others = [a for a in agents if a.id != primary.id]
            if others:
                reviewer = min(
                    others,
                    key=lambda a: (
                        effective_cli(a.cli, a.role) == author_cli,
                        a.role != "manager",
                        a.position,
                    ),
                )
        groups.setdefault(reviewer.id, []).append(t)
    order = [primary.id] + [a.id for a in agents if a.id != primary.id]
    return [(by_id.get(rid, primary), groups[rid]) for rid in order if rid in groups]
