"""Autopilot (ADR 0012): after review, a completion check decides whether the goal is met. When it is
not, the workflow re-plans by itself with the open gaps as feedback, for at most
limits["autopilot_rounds"] rounds; it stops early when a round makes no progress. Every exit leads to
the usual proposal and human decision, and every gated tool call still waits for the human."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import effective_cli
from app.models import Agent, Message, Task, Workflow
from app.orchestration import prompts
from app.orchestration.text import REVIEW_CONTEXT_CHARS, TRUNCATION_NOTE, fit_sections

if TYPE_CHECKING:
    from app.services.context import AppContext

JUDGE_ISSUES_CHARS = 8_000


def autopilot_on(wf: Workflow) -> bool:
    return int(wf.limits.get("autopilot_rounds", 0) or 0) > 0


def judge_for(tasks: list[Task], agents: list[Agent], manager: Agent) -> Agent:
    """The agent most independent of the work: a CLI that wrote the fewest tasks, then not an author,
    then a reviewer, then not the manager. With nobody else, the manager judges."""
    if not agents:
        return manager
    by_id = {a.id: a for a in agents}
    authors = {t.assignee_id for t in tasks}
    cli_count: dict[str, int] = {}
    for t in tasks:
        a = by_id.get(t.assignee_id or "")
        if a is not None:
            c = effective_cli(a.cli, a.role)
            cli_count[c] = cli_count.get(c, 0) + 1
    return min(
        agents,
        key=lambda a: (
            cli_count.get(effective_cli(a.cli, a.role), 0),
            a.id in authors,
            a.role != "reviewer",
            a.role == "manager",
            a.position,
        ),
    )


def _norm(gaps: list[str]) -> set[str]:
    return {" ".join(g.lower().split()) for g in gaps if g.strip()}


class JudgeMixin:
    ctx: AppContext

    async def _judge(self, wf_id: str) -> bool:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            project_id = wf.project_id
            tasks = self._current_tasks(s, wf)
            judge = judge_for(tasks, self._agents(s, project_id), self._manager(s, project_id))
            sections = []
            for t in tasks:
                header = f"### {t.key} {t.title}"
                if t.acceptance_criteria:
                    header += "\nAcceptance criteria:\n" + "\n".join(f"- {c}" for c in t.acceptance_criteria)
                sections.append((header + "\nOutput:", t.output or ""))
            issues = [
                (
                    f"Open issues from the review of {', '.join(r['task_keys'])}:",
                    "\n".join(f"- {i}" for i in r["issues"]),
                )
                for m in self._reviews(s, wf_id, wf.revision)
                if (r := m.data["review_of"])["issues"]
            ]
            previous = self._last_judgement(s, wf_id, before_revision=wf.revision)
            criteria = wf.done_when or (
                "(The human gave no separate completion criteria: the goal itself must be achieved, and every "
                "task's acceptance criteria met.)"
            )
            prompt = (
                f"Goal: {wf.goal}\n\nDone when:\n{prompts.untrusted('completion criteria', criteria)}\n\n"
                "Decide whether the work below meets the completion criteria. You are the completion check of "
                f"autopilot round {wf.autopilot_round + 1}: if it is not done, the team re-plans with the gaps "
                "you list, without the human. Judge only from the outputs and the platform records; a claim "
                f"that something was run counts only when the platform records show it.{TRUNCATION_NOTE}\n\n"
                f"{fit_sections(sections, REVIEW_CONTEXT_CHARS)}{self._observed(s, tasks)}"
                + (f"\n\n{fit_sections(issues, JUDGE_ISSUES_CHARS)}" if issues else "")
                + (
                    "\n\nGaps found by the previous completion check:\n"
                    + "\n".join(f"- {g}" for g in previous["gaps"])
                    + "\nSay in 'progress' whether this round closed at least one of them."
                    if previous
                    else ""
                )
            )
            meta = {"goal": wf.goal, "done_when": wf.done_when, "round": wf.autopilot_round + 1}
            judge_id = judge.id
        _, verdict, msg_id = await self._call(
            project_id=project_id,
            agent_id=judge_id,
            purpose="judge",
            prompt=prompt,
            kind="judge",
            workflow_id=wf_id,
            meta=meta,
        )
        if not isinstance(verdict, prompts.Judgement):
            verdict = prompts.Judgement()
        gaps = [g.strip()[:1000] for g in verdict.gaps if g.strip()][:20]
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            previous = self._last_judgement(s, wf_id, before_revision=wf.revision)
            msg = s.get(Message, msg_id)
            msg.data = {
                **(msg.data or {}),
                "judge_of": {
                    "revision": wf.revision,
                    "round": wf.autopilot_round,
                    "done": verdict.done,
                    "gaps": gaps,
                    "progress": verdict.progress,
                },
            }
            limit = int(wf.limits.get("autopilot_rounds", 0) or 0)
            stop = self._autopilot_stop(wf, verdict.done, gaps, verdict.progress, previous, limit)
            if stop is None:
                self._autopilot_replan(s, wf, gaps, limit)
            else:
                wf.phase = "synthesizing"
                self._system_message(s, project_id, stop, wf_id)
                self.ctx.activity(
                    s, project_id, "system", "autopilot.stopped", stop, workflow_id=wf_id, data={"done": verdict.done}
                )
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf_id})
        return True

    @staticmethod
    def _autopilot_stop(
        wf: Workflow, done: bool, gaps: list[str], progress: bool, previous: dict[str, Any] | None, limit: int
    ) -> str | None:
        """Why autopilot hands over to the human now, or None to re-plan."""
        if done:
            return "Autopilot: the completion check passed. The recommendation goes to you for a decision."
        if not gaps:
            return "Autopilot: the completion check named no gap to work on, so it stops here and you decide."
        if previous is not None and (not progress or _norm(gaps) == _norm(previous["gaps"])):
            return (
                "Autopilot stopped: this round closed none of the gaps the previous check found, so another "
                "round is unlikely to help. Open gaps:\n" + "\n".join(f"- {g}" for g in gaps)
            )
        if wf.autopilot_round >= limit:
            return (
                f"Autopilot stopped: the limit of {limit} round(s) is reached and the completion check still "
                "finds gaps:\n" + "\n".join(f"- {g}" for g in gaps)
            )
        return None

    def _autopilot_replan(self, s: Session, wf: Workflow, gaps: list[str], limit: int) -> None:
        wf.autopilot_round += 1
        wf.revision += 1
        wf.review_round = 0
        wf.phase = "planning"
        wf.feedback = (
            f"Autopilot round {wf.autopilot_round} of {limit}: the completion check found the goal not yet met. "
            "Close these gaps:\n" + "\n".join(f"- {g}" for g in gaps)
        )
        self._system_message(
            s,
            wf.project_id,
            f"Autopilot: not done yet. Re-planning as revision {wf.revision} "
            f"(round {wf.autopilot_round} of {limit}) to close:\n" + "\n".join(f"- {g}" for g in gaps),
            wf.id,
        )
        self.ctx.activity(
            s,
            wf.project_id,
            "system",
            "autopilot.replan",
            f"Autopilot re-planned as revision {wf.revision} (round {wf.autopilot_round} of {limit})",
            workflow_id=wf.id,
            data={"gaps": gaps},
        )

    @staticmethod
    def _last_judgement(s: Session, wf_id: str, before_revision: int) -> dict[str, Any] | None:
        """The latest completion check of an earlier revision, if any."""
        rows = s.scalars(
            select(Message)
            .where(Message.workflow_id == wf_id, Message.kind == "judge", Message.status == "complete")
            .order_by(Message.created_at.desc())
        )
        for m in rows:
            j = (m.data or {}).get("judge_of")
            if j and j.get("revision", 0) < before_revision:
                return j
        return None
