"""Human decisions on gated tool calls and research directions."""

from __future__ import annotations

import copy
import logging
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from app import permissions
from app.models import Agent, Approval, Project, Task, Workflow, utcnow
from app.orchestration.common import EngineError
from app.services import serialize
from app.services.workspace import WorkspaceError
from app.tools import ToolDenied

if TYPE_CHECKING:
    from app.services.context import AppContext

log = logging.getLogger("coralfish.engine")


class ApprovalsMixin:
    ctx: AppContext

    def decide(
        self, project_id: str, approval_id: str, decision: str, note: str = "", selection: list[str] | None = None
    ) -> dict[str, Any]:
        """`selection`: for a staffing approval, the proposed handles the human approves (None = all)."""
        if decision not in ("approve", "reject", "request_changes"):
            raise EngineError("Decision must be approve, reject or request_changes.")
        note = (note or "").strip()
        if decision == "request_changes" and not note:
            raise EngineError("Describe the changes you want.")
        start = False
        kick_jobs = False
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
            elif a.kind == "grant":
                self._decide_grant(s, a, decision, note)
            elif a.kind == "job":
                kick_jobs = self._decide_job(s, a, decision, note)  # type: ignore[attr-defined]
            elif a.kind == "staffing":
                self._decide_staffing(s, a, wf, decision, note, selection)  # type: ignore[attr-defined]
            else:
                self._decide_direction(s, a, wf, decision, note)
            if wf.status in ("waiting_approval", "waiting_job"):  # the runner re-decides what to wait for
                wf.status = "running"
                start = True
            elif a.kind == "job" and wf.status == "running":
                start = True  # every run was rejected: the task continues without them
            self.ctx.emit(s, project_id, "approval.updated", {"id": a.id})
            self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
            out = serialize.approval(a)
            wf_id = wf.id
        if start:
            self.start(wf_id)
        if kick_jobs:
            self._kick_jobs()  # type: ignore[attr-defined]
        return out

    def _decide_grant(self, s: Session, a: Approval, decision: str, note: str) -> None:
        """A permission the manager requested beyond the delegated ceiling. Approve grants it as the
        human's own decision; reject (or request changes, which has nothing to redo) refuses it."""
        task = s.get(Task, a.task_id)
        if task is None:
            return
        grants = copy.deepcopy(task.grants or [])
        for g in grants:
            if g.get("approval_id") == a.id and g.get("status") == "pending":
                g["status"] = "granted" if decision == "approve" else "refused"
                g["source"] = "human" if decision == "approve" else g.get("source", "manager")
                if note:
                    g["note"] = note
        task.grants = grants
        if task.status == "waiting_approval" and not any(g.get("status") == "pending" for g in grants):
            inp = dict(task.input or {})
            task.status = inp.pop("status_before_grants", "pending")
            task.input = inp
        self.ctx.emit(s, a.project_id, "task.updated", {"id": task.id})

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
                ceil = permissions.ceiling(s.get(Project, a.project_id).permissions)
                call["result"] = self.ctx.tools.execute(
                    call["tool"], call["args"], agent.tools if agent else [], ws, approved=True, ceil=ceil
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
            # The redo starts with fresh read rounds.
            task.input = {k: v for k, v in (task.input or {}).items() if k != "reads"}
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
            ws.write_record("decisions", f"{stamp}-{a.id}.md", record)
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
            self._retire_temporary(s, wf)  # type: ignore[attr-defined]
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
            wf.review_round = 0  # rework rounds count per revision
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
