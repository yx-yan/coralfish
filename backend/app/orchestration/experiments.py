"""Experiments as background jobs (ADR 0008, step 4, second part).

A task asks for runs of commands the human named (`experiments` in its reply). Code checks each
request against the task's `experiment.run` grant and the command's typed placeholders, then stores
one `Job` row per run. At `ask` level the runs wait for the human's approval, with their exact argv;
at `delegate` they are queued at once. The task waits in `waiting_job`, a database state like an
approval, and the workflow in `waiting_job`.

Jobs run one at a time in a worker thread under the job sandbox (`services/jobs.py`). When every job
of the task's latest round has ended, the task continues: its next prompt holds each job's status,
the end of its log and its output files. A job that was running when the server stopped is marked
`interrupted` and is never restarted silently; the task continues with that result.
"""

from __future__ import annotations

import asyncio
import logging
import shlex
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import permissions
from app.models import JOB_FINAL, Agent, Approval, Job, Message, Project, Task, Workflow, utcnow
from app.orchestration import prompts
from app.orchestration.text import TRUNCATION_NOTE, fit_sections
from app.services import commands, jobs, serialize, worktree
from app.services.worktree import WorktreeError

if TYPE_CHECKING:
    from app.services.context import AppContext

log = logging.getLogger("researchos.jobs")

EXPERIMENT_ROUNDS = 3
EXPERIMENT_CONTEXT_CHARS = 30_000
LOG_CHARS = 3_000
TEXT_SUFFIXES = (".json", ".csv", ".tsv", ".txt", ".md", ".yaml", ".yml", ".log")
FILE_CHARS = 8_000
MAX_LISTED_FILES = 40


class ExperimentsMixin:
    ctx: AppContext
    _job_loop_task: asyncio.Task[None] | None
    _job_cancels: dict[str, threading.Event]

    # ---- what a task may run -------------------------------------------------------------------
    @staticmethod
    def _experiment_commands(project: Project, task: Task) -> dict[str, list[str]]:
        configured = (project.repo_settings or {}).get("experiment_commands") or {}
        allow = permissions.path_checker(task.grants, permissions.ceiling(project.permissions), "experiment.run")
        if allow is None or not project.repo_path:
            return {}
        return {n: configured[n] for n in sorted(configured) if allow(n)}

    def _experiment_tree(self, s: Session, wf: Workflow, task: Task) -> dict[str, Any]:
        """Where the task's jobs run: the branch of the latest coding task it depends on, or a
        detached worktree at the repository's HEAD. Saved on the task so later rounds use the same."""
        tree = (task.input or {}).get("experiment_tree")
        if tree and Path(tree["worktree"]).is_dir():
            return tree
        deps = [d for d in (s.get(Task, i) for i in reversed(task.depends_on or [])) if d is not None]
        code = next(
            (
                (d.output_data or {}).get("code")
                for d in deps
                if ((d.output_data or {}).get("code") or {}).get("commit")
            ),
            None,
        )
        project = s.get(Project, wf.project_id)
        if code:
            tree = {"worktree": code["worktree"], "branch": code["branch"], "base": code["commit"]}
        else:
            base_dir = self.ctx.settings.data_dir / "worktrees" / project.id
            tree = worktree.create_detached(Path(project.repo_path), base_dir, f"{wf.id}-{task.key}-run")
        task.input = {**(task.input or {}), "experiment_tree": tree}
        return tree

    # ---- requests from a task reply ------------------------------------------------------------
    def _start_experiments(
        self, wf_id: str, task_id: str, agent_id: str, result: prompts.TaskResult, visible: str, msg_id: str
    ) -> tuple[str | None, str | None]:
        """('waiting', None) when jobs were created; ('prompt', text) when every request was refused
        and the agent should try again; (None, None) when the reply asked for no experiments."""
        if not result.experiments:
            return None, None
        queued = False
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            task = s.get(Task, task_id)
            agent = s.get(Agent, agent_id)
            project = s.get(Project, wf.project_id)
            rounds = list((task.input or {}).get("experiments", []))
            allowed = self._experiment_commands(project, task)
            if not allowed or len(rounds) >= EXPERIMENT_ROUNDS:
                return None, None  # no permission or no rounds left: the reply is the answer
            try:
                tree = self._experiment_tree(s, wf, task)
            except WorktreeError as e:
                rounds.append(
                    {
                        "round": len(rounds) + 1,
                        "notes": visible.strip()[:3000],
                        "jobs": [],
                        "refused": [{"command": "*", "error": f"No worktree for the runs: {e}"}],
                    }
                )
                task.input = {**(task.input or {}), "experiments": rounds}
                return "prompt", self._task_prompt(s, wf, task)
            rs = project.repo_settings or {}
            level = permissions.ceiling(project.permissions)["experiment.run"]["level"]
            limits = jobs.limits_for_experiment(rs.get("experiment_limits"))
            n = len(rounds) + 1
            created: list[Job] = []
            refused = []
            for req in result.experiments:
                if req.command not in allowed:
                    refused.append(
                        {
                            "command": req.command,
                            "args": req.args,
                            "error": f"Not an experiment this task may run. Allowed: {', '.join(allowed)}.",
                        }
                    )
                    continue
                job = Job(
                    project_id=project.id,
                    workflow_id=wf.id,
                    task_id=task.id,
                    agent_id=agent.id,
                    round=n,
                    command=req.command,
                    args=req.args,
                    reason=req.reason[:1000],
                    cwd=tree["worktree"],
                    branch=tree.get("branch"),
                    out_dir="",
                    argv=[],
                    limits={"wall_s": limits.wall_s, "mem_mb": limits.mem_mb, "cpu_s": limits.cpu_s},
                    status="awaiting_approval" if level == "ask" else "queued",
                )
                s.add(job)
                s.flush()
                job.out_dir = str(self.ctx.settings.data_dir / "jobs" / project.id / wf.id / job.id)
                try:
                    job.argv = commands.resolve(
                        allowed[req.command], req.args, rs.get("python"), Path(job.out_dir), Path(tree["worktree"])
                    )
                except commands.CommandError as e:
                    s.delete(job)
                    refused.append({"command": req.command, "args": req.args, "error": str(e)})
                    continue
                created.append(job)
            rounds.append(
                {"round": n, "notes": visible.strip()[:3000], "jobs": [j.id for j in created], "refused": refused}
            )
            task.input = {**(task.input or {}), "experiments": rounds}
            msg = s.get(Message, msg_id)
            if msg is not None:
                msg.kind = "experiment_request"
                msg.content = visible.strip() or "Requesting runs: " + ", ".join(r.command for r in result.experiments)
                self.ctx.emit(s, wf.project_id, "message.updated", serialize.message(msg))
            summary = f"{task.key} experiment round {n}: {len(created)} run(s)" + (
                f", {len(refused)} refused" if refused else ""
            )
            self.ctx.activity(
                s,
                wf.project_id,
                agent.handle,
                "experiment.requested",
                summary,
                workflow_id=wf.id,
                task_id=task.id,
                data={"jobs": [j.id for j in created], "refused": refused},
            )
            if not created:
                return "prompt", self._task_prompt(s, wf, task)
            if level == "ask":
                self._ask_for_runs(s, wf, task, agent, created, tree)
            else:
                queued = True
            for j in created:
                self.ctx.emit(s, wf.project_id, "job.updated", {"id": j.id})
            task.status = "waiting_job"
            wf.status = "waiting_job"
            self.ctx.emit(s, wf.project_id, "task.updated", {"id": task.id})
            self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf.id})
        if queued:
            self._kick_jobs()
        return "waiting", None

    def _ask_for_runs(
        self, s: Session, wf: Workflow, task: Task, agent: Agent, created: list[Job], tree: dict[str, Any]
    ) -> None:
        where = f"branch `{tree['branch']}`" if tree.get("branch") else f"the repository's HEAD ({tree['base'][:10]})"
        lines = [
            f"- `{j.id}` {j.command}: `{shlex.join(j.argv)}`" + (f" ({j.reason})" if j.reason else "") for j in created
        ]
        lim = created[0].limits
        a = Approval(
            project_id=wf.project_id,
            workflow_id=wf.id,
            task_id=task.id,
            agent_id=agent.id,
            kind="job",
            title=f"{task.key}: run {len(created)} experiment(s)",
            proposed_action=f"@{agent.handle} wants to run on {where}:\n" + "\n".join(lines),
            reason="; ".join(j.reason for j in created if j.reason) or "Experiment for the task.",
            alternatives=["Reject: nothing runs; the agent continues without these results"],
            expected_outcome="Each run is sandboxed: no network, reads only the worktree, the interpreter and "
            "your data folders, writes only its own output folder.",
            risk=f"Uses this machine for up to {lim['wall_s'] / 60:.0f} min and {lim['mem_mb'] / 1024:.0f} GB "
            "of memory per run, one run at a time.",
            risk_level="medium",
            estimated_cost="No model cost; local compute",
            payload={"job_ids": [j.id for j in created], "argv": {j.id: j.argv for j in created}},
        )
        s.add(a)
        s.flush()
        for j in created:
            j.approval_id = a.id
        self._system_message(
            s,
            wf.project_id,
            f"Approval needed: @{agent.handle} wants to run {len(created)} experiment(s). The task waits until you "
            "decide.",
            wf.id,
        )
        self.ctx.activity(s, wf.project_id, "system", "approval.requested", a.title, workflow_id=wf.id, task_id=task.id)
        self.ctx.emit(s, wf.project_id, "approval.created", {"id": a.id})

    def _decide_job(self, s: Session, a: Approval, decision: str, note: str) -> bool:
        """Approve queues the runs; reject (or request changes) ends them as rejected, with the note
        for the agent. Returns True when jobs were queued."""
        ids = a.payload.get("job_ids") or []
        queued = False
        for j in s.scalars(select(Job).where(Job.id.in_(ids), Job.status == "awaiting_approval")):
            if decision == "approve":
                j.status = "queued"
                queued = True
            else:
                j.status = "rejected"
                j.error = "Rejected by the human" + (f": {note}" if note else ".")
                j.finished_at = utcnow()
            self.ctx.emit(s, a.project_id, "job.updated", {"id": j.id})
        if a.task_id:
            self._settle(s, a.task_id)
        return queued

    # ---- the worker ----------------------------------------------------------------------------
    def _kick_jobs(self) -> None:
        if self._job_loop_task is None or self._job_loop_task.done():
            self._job_loop_task = asyncio.create_task(self._job_loop(), name="job-loop")
            self._background.add(self._job_loop_task)  # type: ignore[attr-defined]
            self._job_loop_task.add_done_callback(self._background.discard)  # type: ignore[attr-defined]

    async def _job_loop(self) -> None:
        while True:
            with self.ctx.tx() as s:
                job = s.scalars(select(Job).where(Job.status == "queued").order_by(Job.created_at)).first()
                if job is None:
                    return
                project = s.get(Project, job.project_id)
                rs = project.repo_settings or {}
                prefixes = list(rs.get("prefixes") or [])
                lim = job.limits or {}
                env, argv = commands.split_env(list(job.argv))
                spec = jobs.JobSpec(
                    argv=argv,
                    env=env,
                    cwd=Path(job.cwd),
                    out_dir=Path(job.out_dir),
                    readable=prefixes + list(rs.get("data_dirs") or []),
                    pythonpath=[str(Path(job.cwd) / x) for x in rs.get("pythonpath") or []],
                    path=[f"{p}/bin" for p in prefixes],
                    limits=jobs.JobLimits(
                        wall_s=lim.get("wall_s", 7200.0),
                        cpu_s=lim.get("cpu_s", 7200),
                        mem_mb=lim.get("mem_mb", 8192),
                        file_mb=4096,
                        open_files=4096,
                    ),
                )
                job.status = "running"
                job.started_at = utcnow()
                job_id, project_id, task_id, wf_id = job.id, job.project_id, job.task_id, job.workflow_id
                self.ctx.activity(
                    s,
                    project_id,
                    "system",
                    "job.started",
                    f"Started {job.command} ({job.id})",
                    workflow_id=wf_id,
                    task_id=task_id,
                )
                self.ctx.emit(s, project_id, "job.updated", {"id": job_id})
            cancel = threading.Event()
            self._job_cancels[job_id] = cancel
            ok, why = jobs.available()
            try:
                if not ok:
                    raise jobs.JobError(why)
                result: jobs.JobResult | None = await asyncio.to_thread(jobs.run, spec, cancel)
                error = None
            except asyncio.CancelledError:
                cancel.set()  # shutdown: the worker thread kills the job; recovery marks it interrupted
                raise
            except (jobs.JobError, OSError) as e:
                result, error = None, str(e)
            finally:
                self._job_cancels.pop(job_id, None)
            start_wf = None
            with self.ctx.tx() as s:
                job = s.get(Job, job_id)
                if job is None:
                    continue
                if result is None:
                    job.status, job.error = "error", error
                else:
                    job.status = result.status
                    job.exit_code = result.exit_code
                    job.duration_s = round(result.duration_s, 2)
                    job.peak_mem_mb = round(result.peak_mem_mb, 1)
                    job.log_tail = result.log_tail
                job.finished_at = utcnow()
                self.ctx.activity(
                    s,
                    project_id,
                    "system",
                    "job.finished",
                    f"{job.command} ({job.id}): {job.status}"
                    + (f", exit code {job.exit_code}" if job.exit_code is not None else ""),
                    workflow_id=wf_id,
                    task_id=task_id,
                    data={
                        "status": job.status,
                        "exit_code": job.exit_code,
                        "duration_s": job.duration_s,
                        "peak_mem_mb": job.peak_mem_mb,
                    },
                )
                self.ctx.emit(s, project_id, "job.updated", {"id": job_id})
                if task_id:
                    start_wf = self._settle(s, task_id)
            if start_wf:
                self.start(start_wf)  # type: ignore[attr-defined]

    def _settle(self, s: Session, task_id: str) -> str | None:
        """When every job of the task's latest round has ended, the task continues. Returns the
        workflow id to start, if any."""
        task = s.get(Task, task_id)
        if task is None or task.status != "waiting_job":
            return None
        rounds = (task.input or {}).get("experiments") or []
        ids = rounds[-1]["jobs"] if rounds else []
        if any(j.status not in JOB_FINAL for j in s.scalars(select(Job).where(Job.id.in_(ids)))):
            return None
        task.status = "in_progress"
        self.ctx.emit(s, task.project_id, "task.updated", {"id": task.id})
        wf = s.get(Workflow, task.workflow_id)
        if wf is not None and wf.status == "waiting_job":
            wf.status = "running"
            self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf.id})
            return wf.id
        return None

    # ---- human controls and recovery -------------------------------------------------------------
    def cancel_job(self, project_id: str, job_id: str) -> None:
        start_wf = None
        with self.ctx.tx() as s:
            job = s.get(Job, job_id)
            if job is None or job.project_id != project_id:
                from app.orchestration.common import EngineError

                raise EngineError("Job not found.", 404)
            if job.status in JOB_FINAL:
                from app.orchestration.common import EngineError

                raise EngineError(f"The job already ended ({job.status}).", 409)
            self.ctx.activity(
                s,
                project_id,
                "human",
                "job.cancelled",
                f"Cancelled {job.command} ({job.id})",
                workflow_id=job.workflow_id,
                task_id=job.task_id,
            )
            if job.status == "running":
                event = self._job_cancels.get(job.id)
                if event is not None:
                    event.set()  # the worker records `cancelled` and continues the task
                    return
                job.status = "interrupted"  # running in no worker: a leftover from a crash
            else:
                job.status = "cancelled"
            job.finished_at = utcnow()
            self._close_job_approval(s, job)
            self.ctx.emit(s, project_id, "job.updated", {"id": job.id})
            if job.task_id:
                start_wf = self._settle(s, job.task_id)
        if start_wf:
            self.start(start_wf)  # type: ignore[attr-defined]

    def _close_job_approval(self, s: Session, job: Job) -> None:
        if not job.approval_id:
            return
        a = s.get(Approval, job.approval_id)
        if a is None or a.status != "pending":
            return
        pending = s.scalars(select(Job).where(Job.approval_id == a.id, Job.status == "awaiting_approval")).first()
        if pending is None:
            a.status = "cancelled"
            a.decided_at = utcnow()
            self.ctx.emit(s, a.project_id, "approval.updated", {"id": a.id})

    def _cancel_workflow_jobs(self, s: Session, wf_id: str) -> None:
        for job in s.scalars(select(Job).where(Job.workflow_id == wf_id, Job.status.not_in(JOB_FINAL))):
            if job.status == "running" and job.id in self._job_cancels:
                self._job_cancels[job.id].set()
                continue
            job.status = "cancelled" if job.status != "running" else "interrupted"
            job.finished_at = utcnow()
            self.ctx.emit(s, job.project_id, "job.updated", {"id": job.id})

    def _recover_jobs(self) -> list[str]:
        """After a restart: running jobs become `interrupted` (never restarted silently), their tasks
        continue; queued jobs run. Returns workflows to start."""
        start: list[str] = []
        queued = False
        with self.ctx.tx() as s:
            for job in s.scalars(select(Job).where(Job.status == "running")):
                job.status = "interrupted"
                job.error = "The server stopped while this job was running. It was not restarted."
                job.finished_at = utcnow()
                self.ctx.activity(
                    s,
                    job.project_id,
                    "system",
                    "job.interrupted",
                    f"{job.command} ({job.id}) was interrupted by a server restart",
                    workflow_id=job.workflow_id,
                    task_id=job.task_id,
                )
                self.ctx.emit(s, job.project_id, "job.updated", {"id": job.id})
            s.flush()
            for task in s.scalars(select(Task).where(Task.status == "waiting_job")):
                wf_id = self._settle(s, task.id)
                if wf_id:
                    start.append(wf_id)
            queued = s.scalars(select(Job).where(Job.status == "queued")).first() is not None
        if queued:
            self._kick_jobs()
        return start

    # ---- the next prompt -------------------------------------------------------------------------
    def _experiment_context(self, s: Session, wf: Workflow, task: Task) -> str:
        project = s.get(Project, wf.project_id)
        allowed = self._experiment_commands(project, task)
        rounds = (task.input or {}).get("experiments") or []
        if not allowed and not rounds:
            return ""
        level = permissions.ceiling(project.permissions)["experiment.run"]["level"]
        lim = jobs.limits_for_experiment((project.repo_settings or {}).get("experiment_limits"))
        out = []
        if allowed:
            lines = []
            for name, argv in allowed.items():
                ps = commands.params(argv)
                args = ", ".join(f"{k} ({v})" for k, v in ps.items()) or "none"
                lines.append(f"- {name}: `{commands.describe(argv)}`; args: {args}")
            tree = (task.input or {}).get("experiment_tree")
            where = (
                f"branch {tree['branch']}"
                if tree and tree.get("branch")
                else "the code your dependencies committed, or the repository's HEAD"
            )
            out.append(
                "\nExperiment commands you may run (named by the human; you give only the args):\n"
                + "\n".join(lines)
                + f"\nRuns use {where}, with no network, up to {lim.wall_s / 60:.0f} min and "
                f"{lim.mem_mb / 1024:.0f} GB each, one at a time. {{out}} is the run's own output folder, the only "
                "place it can write. " + ("Each request waits for the human's approval. " if level == "ask" else "")
            )
        sections = []
        for r in rounds:
            if r.get("notes"):
                sections.append((f"### Round {r['round']}: your notes", r["notes"]))
            for x in r.get("refused") or []:
                sections.append((f"### Round {r['round']}: {x['command']} refused", x["error"]))
            for job in s.scalars(select(Job).where(Job.id.in_(r.get("jobs") or [])).order_by(Job.created_at)):
                sections.append((f"### Round {r['round']}: job {job.id} ({job.command})", self._job_report(job)))
        if sections:
            out.append(f"\nResults of your runs (observed by the platform):{TRUNCATION_NOTE}")
            out.append(fit_sections(sections, EXPERIMENT_CONTEXT_CHARS))
        left = EXPERIMENT_ROUNDS - len(rounds)
        if allowed and left > 0:
            out.append(
                f"\nYou may request up to {left} more round(s) of runs with 'experiments'. Cite the job id "
                "for every number you take from a run; numbers from nowhere else stay unverified."
            )
        elif rounds:
            out.append(
                "\nNo more experiment rounds: answer now with what you have and leave 'experiments' empty. "
                "Cite the job id for every number you take from a run."
            )
        return "\n".join(out)

    @staticmethod
    def _job_report(job: Job) -> str:
        head = f"Status: {job.status}"
        if job.exit_code is not None:
            head += f", exit code {job.exit_code}"
        if job.duration_s is not None:
            head += f", {job.duration_s:.0f} s, peak memory {job.peak_mem_mb or 0:.0f} MB"
        if job.error:
            head += f". {job.error}"
        parts = [head, f"Command: `{shlex.join(job.argv)}`"]
        if job.log_tail:
            parts.append(prompts.untrusted(f"{job.id} output (last lines)", job.log_tail[-LOG_CHARS:]))
        out_dir = Path(job.out_dir)
        files = []
        if out_dir.is_dir():
            for p in sorted(out_dir.rglob("*")):
                rel = p.relative_to(out_dir).as_posix()
                if p.is_symlink() or not p.is_file() or rel in ("sandbox.sb", "output.log") or rel.startswith("tmp/"):
                    continue
                files.append((rel, p))
        if files:
            parts.append(
                "Output files: " + ", ".join(f"{r} ({p.stat().st_size:,} B)" for r, p in files[:MAX_LISTED_FILES])
            )
            budget = 2 * FILE_CHARS
            for rel, p in files[:MAX_LISTED_FILES]:
                if budget <= 0 or p.suffix.lower() not in TEXT_SUFFIXES:
                    continue
                try:
                    text = p.read_bytes()[: FILE_CHARS * 2].decode("utf-8", errors="replace")[:FILE_CHARS]
                except OSError:
                    continue
                budget -= len(text)
                parts.append(prompts.untrusted(f"{job.id}/{rel}", text))
        return "\n".join(parts)
