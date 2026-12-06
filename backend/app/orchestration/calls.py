"""The single place where models are called, plus usage recording and budget checks."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING, Any

from app.agents import effective_cli
from app.models import Agent, Message, ModelCall, Project, Workflow
from app.orchestration import prompts
from app.orchestration.common import (
    AgentCallFailed,
    BudgetExceeded,
    Interrupted,
    WorkflowBlocked,
)
from app.providers.base import ChatTurn, CodingRun, GatewayBlocked, ModelRequest, ProviderError, StreamEvent
from app.services import serialize

if TYPE_CHECKING:
    from app.services.context import AppContext


class CallsMixin:
    ctx: AppContext
    _inflight: dict[str, int]

    # =========================================================================================
    # The single place where models are called.
    # =========================================================================================
    async def _call(
        self,
        *,
        project_id: str,
        agent_id: str,
        purpose: str,
        prompt: str,
        kind: str,
        meta: dict[str, Any],
        workflow_id: str | None = None,
        task_id: str | None = None,
        manual_request_id: str | None = None,
        manual_context: dict[str, Any] | None = None,
        coding: CodingRun | None = None,
    ) -> tuple[str, Any, str]:
        with self.ctx.tx() as s:
            project = s.get(Project, project_id)
            agent = s.get(Agent, agent_id)
            mode, cli, api_provider = project.mode, effective_cli(agent.cli, agent.role), agent.provider
        try:
            route = await self.ctx.providers.route(api_provider, cli, mode)
        except ProviderError as e:
            raise AgentCallFailed(str(e)) from e
        if route.provider is None:
            if coding is not None:
                raise AgentCallFailed("A coding task cannot run through Manual Chat.")
            return await self._manual_call(
                route=route,
                project_id=project_id,
                agent_id=agent_id,
                purpose=purpose,
                prompt=prompt,
                kind=kind,
                workflow_id=workflow_id,
                task_id=task_id,
                manual_request_id=manual_request_id,
                manual_context=manual_context,
            )
        provider = route.provider
        with self.ctx.tx() as s:
            project = s.get(Project, project_id)
            agent = s.get(Agent, agent_id)
            limits = self._limits(s, project, workflow_id)
            if workflow_id:
                # Calls already running in parallel tasks count against the call limit too.
                self._check_budget(s.get(Workflow, workflow_id), limits, pending=self._inflight.get(workflow_id, 0))
            roster = self._agents(s, project_id)
            roster_text = "\n".join(f"- @{a.handle}: {a.name} ({a.role}) - {a.description}" for a in roster)
            system = prompts.system_prompt(agent.system_prompt, purpose, roster_text)
            agent.status = "working"
            self.ctx.emit(s, project_id, "agent.updated", {"id": agent.id})
            msg = Message(
                project_id=project_id,
                workflow_id=workflow_id,
                task_id=task_id,
                author_type="agent",
                agent_id=agent.id,
                kind=kind,
                status="streaming",
                simulated=provider.simulated,
                thread=str(meta.get("thread") or "team"),
            )
            s.add(msg)
            s.flush()
            self.ctx.emit(s, project_id, "message.created", serialize.message(msg))
            msg_id = msg.id
            request = ModelRequest(
                system=system,
                messages=[ChatTurn("user", prompt)],
                # Subscription CLIs take a model alias ("" = the CLI's default); API mode the API model id.
                model=(agent.cli_model or "") if route.billing == "subscription" else agent.model,
                max_output_tokens=agent.max_output_tokens,
                reasoning_effort=agent.reasoning_effort,
                metadata={
                    **meta,
                    "purpose": purpose,
                    "role": agent.role,
                    "roster": [{"handle": a.handle, "role": a.role} for a in roster],
                },
                coding=coding,
            )
            provider_name = provider.name
            model_label = request.model or f"{cli} default"
        billing = route.billing
        session_id: str | None = None
        retry_limit = int(limits.get("retry_limit", 2))
        attempt = 0
        text = ""
        if workflow_id:  # no await since the budget check: checking and reserving are one step
            self._inflight[workflow_id] = self._inflight.get(workflow_id, 0) + 1
        delta_buf: list[str] = []
        last_flush = 0.0

        def _flush_deltas() -> None:
            nonlocal last_flush
            if delta_buf:
                self.ctx.bus.publish(project_id, "message.delta", {"id": msg_id, "text": "".join(delta_buf)})
                delta_buf.clear()
                last_flush = time.monotonic()

        try:
            while True:
                attempt += 1
                text = ""
                usage = None
                t0 = time.monotonic()
                delta_buf.clear()
                last_flush = t0

                try:
                    async for ev in stream_with_timeouts(
                        provider.stream(request),
                        idle_s=self.ctx.settings.provider_idle_timeout_s,
                        total_s=self.ctx.settings.provider_timeout_s,
                        should_stop=(lambda: workflow_id in self._stop) if workflow_id else None,
                    ):
                        if workflow_id and workflow_id in self._stop:
                            raise Interrupted()
                        if ev.type == "delta" and ev.text:
                            text += ev.text
                            delta_buf.append(ev.text)
                            if time.monotonic() - last_flush >= 0.035:
                                _flush_deltas()
                        elif ev.type == "done":
                            _flush_deltas()
                            usage = ev.usage
                            session_id = ev.session_id
                    _flush_deltas()
                    visible, data, reason = prompts.split_reply_detailed(text)
                    parsed = prompts.parse_output(purpose, data, reason)
                    if not visible:
                        visible = prompts.fallback_visible(purpose, parsed)
                except GatewayBlocked as e:
                    _flush_deltas()
                    if e.started:
                        self._record_call(
                            project_id,
                            workflow_id,
                            task_id,
                            agent_id,
                            provider_name,
                            model_label,
                            purpose,
                            False,
                            e.usage,
                            t0,
                            error=str(e),
                            billing=billing,
                        )
                    reason = str(e)
                    if e.resets_at:
                        reason += f" Resets at {time.strftime('%Y-%m-%d %H:%M', time.localtime(e.resets_at))}."
                    self._finish_turn(
                        project_id,
                        msg_id,
                        agent_id,
                        status="stopped",
                        content=(
                            (text + "\n\n" if text else "") + f"**Paused by the Agent Gateway ({e.kind}):** {reason}"
                        ),
                        activity=(f"gateway.{e.kind}", f"@{agent.handle}: {reason}"),
                        workflow_id=workflow_id,
                        task_id=task_id,
                    )
                    raise WorkflowBlocked(reason) from e
                except (ProviderError, TimeoutError, prompts.OutputError) as e:
                    _flush_deltas()
                    err = str(e) or "The model call timed out."
                    retryable = not isinstance(e, ProviderError) or e.retryable
                    # A failed call is still billed: keep whatever usage the provider reported.
                    billed = usage or getattr(e, "usage", None)
                    self._record_call(
                        project_id,
                        workflow_id,
                        task_id,
                        agent_id,
                        provider_name,
                        model_label,
                        purpose,
                        provider.simulated,
                        billed,
                        t0,
                        error=err,
                        billing=billing,
                    )
                    if retryable and attempt <= retry_limit:
                        with self.ctx.tx() as s:
                            m = s.get(Message, msg_id)
                            m.content = ""
                            self.ctx.activity(
                                s,
                                project_id,
                                "system",
                                "model.retry",
                                f"Retrying @{agent.handle} ({attempt}/{retry_limit}): {err}",
                                workflow_id=workflow_id,
                                task_id=task_id,
                            )
                            self.ctx.emit(s, project_id, "message.updated", serialize.message(m))
                        await asyncio.sleep(self.ctx.settings.retry_backoff_s * attempt)
                        if workflow_id:
                            with self.ctx.tx() as s:
                                self._check_budget(s.get(Workflow, workflow_id), limits)
                        continue
                    self._finish_turn(
                        project_id,
                        msg_id,
                        agent_id,
                        status="error",
                        content=f"**Model call failed** after {attempt} attempt(s): {err}",
                        data={"raw_reply_tail": text[-3000:]} if text else None,
                        activity=("model.failed", f"@{agent.handle}: {err}"),
                        workflow_id=workflow_id,
                        task_id=task_id,
                    )
                    raise AgentCallFailed(err) from e
                break
        except (Interrupted, BudgetExceeded, asyncio.CancelledError) as e:
            if not isinstance(e, asyncio.CancelledError):
                self._finish_turn(
                    project_id,
                    msg_id,
                    agent_id,
                    status="stopped",
                    content=(text + "\n\n" if text else "") + "*Stopped before completion.*",
                )
            raise
        finally:
            if workflow_id:
                self._inflight[workflow_id] -= 1
                if not self._inflight[workflow_id]:
                    del self._inflight[workflow_id]
        self._record_call(
            project_id,
            workflow_id,
            task_id,
            agent_id,
            provider_name,
            model_label,
            purpose,
            provider.simulated,
            usage,
            t0,
            billing=billing,
            session_id=session_id,
        )
        answered = {"via": billing, "provider": provider_name, "model": model_label}
        self._finish_turn(
            project_id,
            msg_id,
            agent_id,
            status="complete",
            content=visible,
            data={**(data or {}), **answered} if billing != "simulated" else (data or {}),
        )
        return visible, parsed, msg_id

    def _finish_turn(
        self,
        project_id: str,
        msg_id: str,
        agent_id: str,
        *,
        status: str,
        content: str,
        data: dict[str, Any] | None = None,
        activity: tuple[str, str] | None = None,
        workflow_id: str | None = None,
        task_id: str | None = None,
    ) -> None:
        with self.ctx.tx() as s:
            m = s.get(Message, msg_id)
            m.status = status
            m.content = content
            if data is not None:
                m.data = data
            s.get(Agent, agent_id).status = "idle"
            if activity is not None:
                self.ctx.activity(
                    s, project_id, "system", activity[0], activity[1], workflow_id=workflow_id, task_id=task_id
                )
            self.ctx.emit(s, project_id, "message.updated", serialize.message(m))
            self.ctx.emit(s, project_id, "agent.updated", {"id": agent_id})

    def _record_call(
        self,
        project_id,
        workflow_id,
        task_id,
        agent_id,
        provider,
        model,
        purpose,
        simulated,
        usage,
        t0,
        error: str | None = None,
        billing: str | None = None,
        session_id: str | None = None,
    ) -> None:
        tin = usage.input_tokens if usage else None
        tout = usage.output_tokens if usage else None
        if billing in ("subscription", "manual"):
            cost: float | None = 0.0  # no extra charge: covered by the plan, or answered in a web app
        else:
            cost = None if simulated else self.ctx.providers.prices.estimate(model, tin, tout)
        with self.ctx.tx() as s:
            s.add(
                ModelCall(
                    project_id=project_id,
                    workflow_id=workflow_id,
                    task_id=task_id,
                    agent_id=agent_id,
                    provider=provider,
                    model=model,
                    purpose=purpose,
                    simulated=simulated,
                    ok=error is None,
                    error=error,
                    tokens_in=tin,
                    tokens_out=tout,
                    cost_usd=cost,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    billing=billing,
                    session_id=session_id,
                )
            )
            if workflow_id:
                wf = s.get(Workflow, workflow_id)
                wf.iterations += 1
                # A real call that failed without reporting usage may still have been billed,
                # so totals become "unavailable" rather than silently too low.
                unknown_billing = error is None or not simulated
                if tin is None or tout is None:
                    if unknown_billing:
                        wf.tokens_known = False
                else:
                    wf.tokens_in += tin
                    wf.tokens_out += tout
                if cost is None:
                    if unknown_billing:
                        wf.cost_known = False
                else:
                    wf.cost_usd += cost
                self.ctx.emit(s, project_id, "workflow.updated", {"id": workflow_id})
            self.ctx.emit(s, project_id, "usage.updated", {})

    def _check_budget(self, wf: Workflow, limits: dict[str, Any], pending: int = 0) -> None:
        if wf.iterations + pending >= int(limits["max_iterations"]):
            raise BudgetExceeded(f"Reached the limit of {limits['max_iterations']} model calls for this workflow.")
        if wf.tokens_in + wf.tokens_out >= int(limits["max_tokens"]):
            raise BudgetExceeded(f"Reached the token budget ({limits['max_tokens']} tokens).")
        if wf.cost_usd >= float(limits["max_cost_usd"]):
            raise BudgetExceeded(f"Reached the estimated cost budget (${limits['max_cost_usd']}).")
        started = self._run_started.get(wf.id)
        active = wf.active_seconds + (time.monotonic() - started if started else 0)
        if active >= float(limits["timeout_s"]):
            raise BudgetExceeded(f"Reached the execution time limit ({limits['timeout_s']} s).")


async def stream_with_timeouts(
    gen: AsyncIterator[StreamEvent],
    *,
    idle_s: float,
    total_s: float,
    should_stop: Callable[[], bool] | None = None,
    poll_s: float = 0.5,
):
    """Yield events from a provider stream; fail if it goes silent for `idle_s` or runs past `total_s`.

    `should_stop` is polled while waiting, so a pause or cancel interrupts even a silent stream. The
    pending read is cancelled and the generator closed, which lets CLI adapters kill their process.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + total_s
    it = gen.__aiter__()
    pending: asyncio.Future[StreamEvent] | None = None
    try:
        while True:
            pending = asyncio.ensure_future(it.__anext__())
            idle_deadline = loop.time() + idle_s
            while not pending.done():
                now = loop.time()
                if now >= deadline:
                    raise TimeoutError(f"The model call exceeded {total_s:.0f} s.")
                if now >= idle_deadline:
                    raise TimeoutError(f"The provider sent no data for {idle_s:.0f} s.")
                await asyncio.wait({pending}, timeout=min(poll_s, deadline - now, idle_deadline - now))
                if should_stop is not None and should_stop():
                    raise Interrupted()
            try:
                ev = pending.result()
            except StopAsyncIteration:
                pending = None
                return
            pending = None
            yield ev
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        aclose = getattr(it, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception:  # noqa: BLE001 - closing a broken stream must not mask the real error
                pass
