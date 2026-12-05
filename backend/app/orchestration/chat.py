"""Chat outside a workflow: @mentions route directly, otherwise the manager answers or hands off."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.models import Agent, Message
from app.orchestration import prompts
from app.orchestration.common import (
    MENTION,
    AgentCallFailed,
    ManualReplyRequired,
    WorkflowBlocked,
)
from app.orchestration.text import clip

if TYPE_CHECKING:
    from app.services.context import AppContext

log = logging.getLogger("researchos.engine")


class ChatMixin:
    ctx: AppContext

    # =========================================================================================
    # Chat (no workflow): @mentions route directly; otherwise the manager answers or hands off.
    # =========================================================================================
    async def _chat_reply(self, project_id: str, content: str, thread: str = "team") -> None:
        """Team thread: @mentions route directly, otherwise the manager answers or hands off. An agent's
        own thread (thread = its id): only that agent answers, from that thread's history."""
        with self.ctx.tx() as s:
            agents = self._agents(s, project_id)
            by_handle = {a.handle.lower(): a for a in agents}
            mentioned: list[Agent] = []
            if thread == "team":
                for h in MENTION.findall(content):
                    a = by_handle.get(h.lower())
                    if a and a not in mentioned:
                        mentioned.append(a)
            manager = self._manager(s, project_id)
            recent = list(
                s.scalars(
                    select(Message)
                    .where(
                        Message.project_id == project_id,
                        Message.kind.in_(("chat", "goal")),
                        Message.thread == thread,
                    )
                    .order_by(Message.created_at.desc())
                    .limit(20)
                )
            )
            names = {a.id: a.handle for a in self._agents(s, project_id, include_disabled=True)}
            transcript = "\n".join(
                f"{'human' if m.author_type == 'user' else '@' + names.get(m.agent_id or '', 'system')}: "
                f"{clip(m.content, 1200)}"
                for m in reversed(recent)
            )
            mentioned_ids = [a.id for a in mentioned[:3]]
            manager_id = manager.id
            direct = next((a.id for a in agents if a.id == thread), None)
        prompt = f"Recent conversation:\n{transcript}\n\nReply to the human's latest message:\n{content}"
        if thread != "team":
            if direct:
                await self._chat_turn(
                    project_id,
                    direct,
                    prompt,
                    {"user_message": content, "is_handoff": True, "thread": thread},
                    may_hand_off=False,
                )
            return
        if mentioned_ids:
            for aid in mentioned_ids:
                await self._chat_turn(
                    project_id,
                    aid,
                    prompt,
                    {"user_message": content, "is_handoff": True, "thread": "team"},
                    may_hand_off=False,
                )
            return
        await self._chat_turn(
            project_id,
            manager_id,
            prompt,
            {"user_message": content, "is_handoff": False, "thread": "team"},
            may_hand_off=True,
        )

    async def _chat_turn(
        self,
        project_id: str,
        agent_id: str,
        prompt: str,
        meta: dict[str, Any],
        *,
        may_hand_off: bool,
        manual_request_id: str | None = None,
    ) -> None:
        """One agent's chat reply; the manager may hand off to a teammate, who then replies in turn."""
        try:
            _, handoff, _ = await self._call(
                project_id=project_id,
                agent_id=agent_id,
                purpose="chat",
                prompt=prompt,
                kind="chat",
                meta=meta,
                manual_request_id=manual_request_id,
                manual_context={"prompt": prompt, "meta": meta, "may_hand_off": may_hand_off},
            )
        except ManualReplyRequired:
            return  # continues in _resume_manual_chat once the human imports the reply
        except (AgentCallFailed, WorkflowBlocked):
            log.info("chat reply failed in project %s", project_id)
            return
        if not (may_hand_off and isinstance(handoff, prompts.Handoff) and handoff.handoff):
            return
        with self.ctx.tx() as s:
            target = next(
                (a for a in self._agents(s, project_id) if a.handle.lower() == handoff.handoff.lstrip("@").lower()),
                None,
            )
            target_id = target.id if target and target.id != agent_id else None
        if target_id:
            ask = handoff.handoff_message or meta.get("user_message", "")
            await self._chat_turn(
                project_id,
                target_id,
                f"{prompt}\n\nThe manager handed this to you: {ask}",
                {"user_message": ask, "is_handoff": True, "thread": meta.get("thread", "team")},
                may_hand_off=False,
            )
