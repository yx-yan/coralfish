"""Coding tasks: worktree setup, the post-run code check and commit, and allowlisted test runs (ADR 0008)."""

from __future__ import annotations

import asyncio
import copy
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from app import permissions
from app.agents import effective_cli
from app.models import Agent, Project, Task, Workflow
from app.orchestration.common import (
    AgentCallFailed,
)
from app.providers.base import CodingRun
from app.services import jobs, stage, worktree

if TYPE_CHECKING:
    from app.services.context import AppContext


MAX_TEST_COMMANDS = 3

CODING_CLIS = {"codex_cli": "Codex CLI", "claude_code": "Claude Code"}


class CodingMixin:
    """Coding tasks on their own branch, and the tests run on it."""

    ctx: AppContext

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
