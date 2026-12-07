"""Phase handlers: plan, execute tasks, review, synthesize, report. Planning, execution, coding and review
live in their own modules; this one holds the last two phases and combines them for the engine."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select

from app.models import Message, Workflow, utcnow
from app.orchestration import prompts
from app.orchestration.text import (
    SYNTHESIS_REVIEW_CHARS,
    fit_sections,
)

if TYPE_CHECKING:
    from app.services.context import AppContext
from app.orchestration.coding import CodingMixin
from app.orchestration.execution import ExecutionMixin
from app.orchestration.judge import JudgeMixin
from app.orchestration.planning import PlanningMixin
from app.orchestration.review import ReviewMixin


class PhasesMixin(PlanningMixin, ExecutionMixin, CodingMixin, ReviewMixin, JudgeMixin):
    ctx: AppContext

    # =========================================================================================
    # Phase handlers. Each returns True to continue, False to stop the runner.
    # =========================================================================================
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
                + self._judgement_note(s, wf)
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

    def _judgement_note(self, s, wf: Workflow) -> str:
        """Autopilot's last completion check of this revision, for the recommendation."""
        j = self._last_judgement(s, wf.id, before_revision=wf.revision + 1)
        if not j or j.get("revision") != wf.revision:
            return ""
        rounds = f" after {wf.autopilot_round} automatic re-plan(s)" if wf.autopilot_round else ""
        if j.get("done"):
            return f"\n\nAutopilot{rounds}: the completion check found the completion criteria met."
        return f"\n\nAutopilot{rounds}: the completion check still finds these gaps; name them plainly:\n" + "\n".join(
            f"- {g}" for g in j.get("gaps") or []
        )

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
