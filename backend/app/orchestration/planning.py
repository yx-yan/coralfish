"""Planning: the manager's plan, its permission grants, and what it is shown of the repository and folder."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import permissions
from app.models import Agent, Project, Task, Workflow
from app.orchestration import prompts
from app.orchestration.common import (
    BudgetExceeded,
)
from app.orchestration.staffing import active_agents, check_proposals
from app.services import commands
from app.services.repo import RepoError
from app.services.workspace import WorkspaceError

if TYPE_CHECKING:
    from app.services.context import AppContext


class PlanningMixin:
    """Turns a goal into persisted tasks with agents and permission grants."""

    ctx: AppContext

    async def _plan(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            # Autopilot re-plans have their own limit (autopilot_rounds); this one counts the human's.
            if wf.revision - wf.autopilot_round > int(wf.limits.get("max_revisions", 3)):
                raise BudgetExceeded(f"Reached the maximum of {wf.limits.get('max_revisions')} re-plans.")
            manager = self._manager(s, wf.project_id)
            project_id, goal, revision, feedback = wf.project_id, wf.goal, wf.revision, wf.feedback
            autopilot_replan = bool(feedback) and feedback.startswith("Autopilot round ")
            if wf.done_when:
                goal_extra = f"\nDone when (the completion criteria the work is checked against):\n{wf.done_when}\n"
            else:
                goal_extra = ""
            memory = self.ctx.memory.context_for(s, project_id, goal)
            previous = ""
            if revision:
                prev = s.scalars(select(Task).where(Task.workflow_id == wf_id, Task.revision == revision - 1))
                previous = "\n".join(f"- {t.key} {t.title}: {(t.output_data or {}).get('summary', '')}" for t in prev)
            files = self._files_context(project_id, wf.input_files)
            repo_note = self._repo_for_planning(s, project_id)
        prompt = f"Goal from the human:\n{goal}\n{goal_extra}\nProject memory:\n{memory}\n"
        if files:
            prompt += f"\nReferenced files:\n{files}\n"
        if repo_note:
            prompt += repo_note
        if revision:
            prompt += (
                f"\nThis is revision {revision}. "
                + ("The completion check" if autopilot_replan else "The human")
                + f" requested changes:\n{feedback}\n"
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
