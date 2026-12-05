"""Manual Chat: the human relays a prompt through a vendor's web app and imports the reply."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, ManualRequest, Message, Project, Workflow
from app.orchestration import prompts
from app.orchestration.common import (
    EngineError,
    ManualReplyRequired,
)
from app.providers.registry import Route
from app.services import serialize

if TYPE_CHECKING:
    from app.services.context import AppContext


class ManualChatMixin:
    ctx: AppContext

    # =========================================================================================
    # Manual Chat: the human relays a prompt through a vendor's web app and imports the reply.
    # =========================================================================================
    def import_manual(self, project_id: str, request_id: str, reply: str) -> dict[str, Any]:
        if not reply.strip():
            raise EngineError("The reply is empty.", 400)
        wf_id: str | None = None
        restart = False
        with self.ctx.tx() as s:
            row = s.get(ManualRequest, request_id)
            if row is None or row.project_id != project_id:
                raise EngineError("Manual request not found.", 404)
            if row.status != "pending":
                raise EngineError(f"This request is already {row.status}.", 409)
            if row.workflow_id:
                wf = s.get(Workflow, row.workflow_id)
                if wf is None or wf.status in ("completed", "cancelled", "failed"):
                    raise EngineError(
                        f"The workflow is {wf.status if wf else 'gone'}; nothing waits for this reply.", 409
                    )
                wf_id = wf.id
                if wf.status == "waiting_input":
                    wf.status = "running"
                    wf.error = None
                    restart = True
                    self.ctx.emit(s, project_id, "workflow.updated", {"id": wf.id})
            row.reply = reply
            row.status = "answered"
            row.error = None
            agent = s.get(Agent, row.agent_id) if row.agent_id else None
            self.ctx.activity(
                s,
                project_id,
                "human",
                "manual.imported",
                f"Imported a reply for @{agent.handle if agent else 'agent'} ({row.purpose})",
                workflow_id=row.workflow_id,
                task_id=row.task_id,
            )
            self.ctx.emit(s, project_id, "manual.updated", {"id": row.id})
            out = serialize.manual_request(row)
        if restart and wf_id:
            self.start(wf_id)
        elif wf_id is None:
            self.spawn(self._resume_manual_chat(request_id))
        return out

    async def _resume_manual_chat(self, request_id: str) -> None:
        with self.ctx.tx() as s:
            row = s.get(ManualRequest, request_id)
            if row is None or row.agent_id is None:
                return
            project_id, agent_id, c = row.project_id, row.agent_id, dict(row.context or {})
        await self._chat_turn(
            project_id,
            agent_id,
            c.get("prompt", ""),
            c.get("meta", {}),
            may_hand_off=bool(c.get("may_hand_off")),
            manual_request_id=request_id,
        )

    def _cancel_manual(self, s: Session, wf_id: str) -> None:
        for m in s.scalars(
            select(ManualRequest).where(ManualRequest.workflow_id == wf_id, ManualRequest.status == "pending")
        ):
            m.status = "cancelled"
            self.ctx.emit(s, m.project_id, "manual.updated", {"id": m.id})

    def _wait_for_manual(self, wf_id: str, request_id: str) -> None:
        with self.ctx.tx() as s:
            wf = s.get(Workflow, wf_id)
            if wf is None or wf.status != "running":
                return
            wf.status = "waiting_input"
            wf.error = None
            row = s.get(ManualRequest, request_id)
            agent = s.get(Agent, row.agent_id) if row and row.agent_id else None
            self.ctx.activity(
                s,
                wf.project_id,
                "system",
                "workflow.waiting_input",
                f"Waiting for a manual reply for @{agent.handle if agent else 'agent'}",
                workflow_id=wf_id,
            )
            self.ctx.emit(s, wf.project_id, "workflow.updated", {"id": wf_id})

    @staticmethod
    def _manual_prompt(request_id: str, target: str, system: str, prompt: str) -> str:
        return (
            f"[ResearchOS manual request {request_id}. Paste all of this into a new chat in {target}, "
            "then copy the whole answer back into ResearchOS.]\n\n"
            f"# Your instructions\n\n{system}\n\n# Your input\n\n{prompt}\n\n"
            "Answer in markdown and end with exactly one fenced ```json block that follows the schema above. "
            "When you copy the answer back, the ``` marks may get lost; that is fine as long as the JSON "
            "object is the last thing in the text."
        )

    async def _manual_call(
        self,
        *,
        route: Route,
        project_id: str,
        agent_id: str,
        purpose: str,
        prompt: str,
        kind: str,
        workflow_id: str | None,
        task_id: str | None,
        manual_request_id: str | None,
        manual_context: dict[str, Any] | None,
    ) -> tuple[str, Any, str]:
        """Use an imported reply if one is waiting; otherwise create a prompt for the human to relay."""
        t0 = time.monotonic()
        waiting: str | None = None
        reply: str | None = None
        with self.ctx.tx() as s:
            project = s.get(Project, project_id)
            agent = s.get(Agent, agent_id)
            if workflow_id:
                self._check_budget(s.get(Workflow, workflow_id), self._limits(s, project, workflow_id))
            row: ManualRequest | None = None
            if manual_request_id:
                row = s.get(ManualRequest, manual_request_id)
            elif workflow_id:
                row = s.scalars(
                    select(ManualRequest)
                    .where(
                        ManualRequest.workflow_id == workflow_id,
                        ManualRequest.task_id == task_id if task_id else ManualRequest.task_id.is_(None),
                        ManualRequest.agent_id == agent_id,
                        ManualRequest.purpose == purpose,
                        ManualRequest.status.in_(("pending", "answered")),
                    )
                    .order_by(ManualRequest.created_at.desc())
                ).first()
            if row is not None and row.status == "answered":
                reply = row.reply or ""
                row_id = row.id
            elif row is not None and row.status == "pending":
                waiting = row.id
            else:
                roster = "\n".join(
                    f"- @{a.handle}: {a.name} ({a.role}) - {a.description}" for a in self._agents(s, project_id)
                )
                system = prompts.system_prompt(agent.system_prompt, purpose, roster)
                row = ManualRequest(
                    project_id=project_id,
                    workflow_id=workflow_id,
                    task_id=task_id,
                    agent_id=agent_id,
                    purpose=purpose,
                    kind=kind,
                    target=route.manual_target,
                    reason=route.manual_reason,
                    prompt="",
                    context=manual_context or {},
                )
                s.add(row)
                s.flush()
                row.prompt = self._manual_prompt(row.id, route.manual_target, system, prompt)
                waiting = row.id
                self._system_message(
                    s,
                    project_id,
                    f"@{agent.handle}'s {purpose.replace('_', ' ')} is waiting for you in the Manual inbox: copy the "
                    f"prompt into {route.manual_target}, then import the answer. ({route.manual_reason})",
                    workflow_id,
                )
                self.ctx.activity(
                    s,
                    project_id,
                    "system",
                    "manual.created",
                    f"Manual prompt for @{agent.handle} ({purpose})",
                    workflow_id=workflow_id,
                    task_id=task_id,
                )
                self.ctx.emit(s, project_id, "manual.updated", {"id": row.id})
        if waiting:
            raise ManualReplyRequired(waiting)
        assert reply is not None
        try:
            visible, data, reason = prompts.split_reply_detailed(reply)
            parsed = prompts.parse_output(purpose, data, reason)
            if not visible:
                visible = prompts.fallback_visible(purpose, parsed)
        except prompts.OutputError as e:
            with self.ctx.tx() as s:
                old = s.get(ManualRequest, row_id)
                old.status = "invalid"
                old.error = str(e)
                again = ManualRequest(
                    project_id=old.project_id,
                    workflow_id=old.workflow_id,
                    task_id=old.task_id,
                    agent_id=old.agent_id,
                    purpose=old.purpose,
                    kind=old.kind,
                    target=old.target,
                    reason=f"The previous reply could not be used: {e}",
                    prompt=old.prompt,
                    context=old.context,
                )
                s.add(again)
                s.flush()
                self._system_message(
                    s,
                    project_id,
                    f"The imported reply could not be used ({e}). The prompt is back in the Manual inbox.",
                    workflow_id,
                )
                self.ctx.emit(s, project_id, "manual.updated", {"id": again.id})
                again_id = again.id
            raise ManualReplyRequired(again_id) from e
        with self.ctx.tx() as s:
            msg = Message(
                project_id=project_id,
                workflow_id=workflow_id,
                task_id=task_id,
                author_type="agent",
                agent_id=agent_id,
                kind=kind,
                content=visible,
                data={**(data or {}), "via": "manual", "provider": "manual"},
                status="complete",
                simulated=False,
                thread=str(((manual_context or {}).get("meta") or {}).get("thread") or "team"),
            )
            s.add(msg)
            s.flush()
            r = s.get(ManualRequest, row_id)
            r.status = "consumed"
            r.message_id = msg.id
            self.ctx.emit(s, project_id, "message.created", serialize.message(msg))
            self.ctx.emit(s, project_id, "manual.updated", {"id": row_id})
            msg_id = msg.id
        self._record_call(
            project_id, workflow_id, task_id, agent_id, "manual", "manual", purpose, False, None, t0, billing="manual"
        )
        return visible, parsed, msg_id
