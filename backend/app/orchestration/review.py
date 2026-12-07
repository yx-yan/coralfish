"""Peer review: who reviews what, the evidence reviewers see, and automatic rework on a "revise" verdict."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import permissions
from app.agents import effective_cli
from app.models import Agent, Job, Message, Project, Task, Workflow
from app.orchestration import prompts
from app.orchestration.judge import autopilot_on
from app.orchestration.text import (
    REPO_READS_CONTEXT_CHARS,
    REVIEW_CONTEXT_CHARS,
    TRUNCATION_NOTE,
    fit_sections,
)
from app.services import serialize, worktree
from app.services.context import DEFAULT_LIMITS
from app.services.repo import RepoView
from app.services.worktree import WorktreeError
from app.tools import ToolDenied, run_repo_read

if TYPE_CHECKING:
    from app.services.context import AppContext


REVIEW_READ_ROUNDS = 3
PREVIOUS_OUTPUT_CHARS = 12_000  # a reworked task sees its previous attempt, up to this size


def _pytest_summary(log: str) -> str:
    """The final pytest line ('92 passed in 4.12s'), if the log has one."""
    for line in reversed(log.strip().splitlines()):
        if " passed" in line or " failed" in line or " error" in line:
            return line.strip(" =")
    return ""


TEST_LOG_REVIEW_CHARS = 2000


class ReviewMixin:
    """Peer review of the tasks, and sending tasks back for rework."""

    ctx: AppContext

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
                wf.phase = "judging" if autopilot_on(wf) else "synthesizing"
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
        return out + ReviewMixin._tests_for_review(code.get("tests"))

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
