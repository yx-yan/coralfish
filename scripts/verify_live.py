#!/usr/bin/env python3
"""Verify a real provider with real (billed) API calls. OPTIONAL: ResearchOS never needs a paid API.

For the subscription CLIs use scripts/verify_subscription.py instead.

    backend/.venv/bin/python scripts/verify_live.py                 # one short call (smoke test)
    backend/.venv/bin/python scripts/verify_live.py --workflow      # plus the full demo workflow, Live mode

Reads keys from .env like the app does. Prints usage and estimated cost, never the key. The workflow
run uses a throwaway data directory, auto-approves both gates and stops at the cost/call limits below.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.agents import DEMO_GOAL  # noqa: E402
from app.config import Settings  # noqa: E402
from app.models import Agent, Approval, ModelCall, Project, Task, Workflow  # noqa: E402
from app.providers.base import ChatTurn, ModelRequest  # noqa: E402
from app.providers.registry import ProviderRegistry  # noqa: E402


async def smoke(settings: Settings, provider: str, model: str) -> bool:
    reg = ProviderRegistry(settings)
    p = reg.resolve(provider, "live")
    if not p.is_configured():
        print(f"[smoke] {provider}: no API key configured (.env). Nothing was called.")
        return False
    req = ModelRequest(
        system="You are a connectivity check. Answer in one short sentence.",
        messages=[ChatTurn("user", "Reply with the word OK and the name of the model family you are.")],
        model=model,
        max_output_tokens=1000,
    )
    t0 = time.monotonic()
    text, usage = "", None
    async for ev in p.stream(req):
        if ev.type == "delta":
            text += ev.text
        else:
            usage = ev.usage
    cost = reg.prices.estimate(model, usage.input_tokens, usage.output_tokens) if usage else None
    print(f"[smoke] {provider}/{model} in {time.monotonic() - t0:.1f}s")
    print(f"        reply: {text.strip()[:200]!r}")
    print(f"        tokens in/out: {usage.input_tokens if usage else None}/{usage.output_tokens if usage else None}")
    print(f"        est. cost (upper bound): {'unavailable' if cost is None else f'${cost:.6f}'}")
    return bool(text.strip())


async def workflow(settings_kwargs: dict) -> bool:
    from app.services.context import AppContext

    data = Path(tempfile.mkdtemp(prefix="researchos-live-"))
    # This script is the explicit, human-run paid API check, so it turns the optional API mode on.
    settings = Settings(
        **settings_kwargs,
        RESEARCHOS_DATA_DIR=str(data),
        RESEARCHOS_MOCK_DELAY_MS="0",
        RESEARCHOS_ALLOW_PAID_API="true",
    )
    ctx = AppContext(settings)
    await ctx.startup()
    try:
        with ctx.tx() as s:
            project = s.scalars(select(Project)).first()
            project.mode = "live"
            project.live_acknowledged = True
            project.limits = {**project.limits, "max_iterations": 15, "max_cost_usd": 0.5}
            pid = project.id
        wid = ctx.engine.post_message(pid, DEMO_GOAL, "goal")["workflow"]["id"]
        t0 = time.monotonic()
        for _ in range(6):  # at most a few gates, each auto-approved
            await ctx.engine.idle(timeout=900)
            with ctx.tx() as s:
                wf = s.get(Workflow, wid)
                pending = s.scalars(
                    select(Approval).where(Approval.workflow_id == wid, Approval.status == "pending")
                ).all()
                status = wf.status
                gates = [(a.id, a.kind, a.title) for a in pending]
            if status != "waiting_approval":
                break
            for aid, kind, title in gates:
                print(f"[workflow] gate: [{kind}] {title} -> approve")
                ctx.engine.decide(pid, aid, "approve", "Approved by verify_live.py")
        await ctx.engine.idle(timeout=900)

        with ctx.tx() as s:
            wf = s.get(Workflow, wid)
            calls = s.scalars(select(ModelCall).where(ModelCall.workflow_id == wid).order_by(ModelCall.id)).all()
            agents = {a.id: a.handle for a in s.scalars(select(Agent))}
            tasks = s.scalars(select(Task).where(Task.workflow_id == wid)).all()
            print(f"\n[workflow] status={wf.status} phase={wf.phase} in {time.monotonic() - t0:.0f}s")
            if wf.error:
                print(f"           error: {wf.error}")
            print(f"           tasks: {[(t.key, t.status) for t in tasks]}")
            print(f"           report: {wf.report_path}  (data dir: {data})")
            total = 0.0
            for c in calls:
                total += c.cost_usd or 0
                cost = "n/a" if c.cost_usd is None else f"${c.cost_usd:.5f}"
                err = f"  ERROR: {c.error}" if c.error else ""
                print(
                    f"           {c.purpose:<13} @{agents.get(c.agent_id, '?'):<11} {c.model:<16} "
                    f"in={c.tokens_in} out={c.tokens_out} {c.duration_ms / 1000:.1f}s {cost}{err}"
                )
            print(
                f"           model calls: {len(calls)}, failed: {sum(not c.ok for c in calls)}, "
                f"est. cost (upper bound): ${total:.4f}"
            )
            return wf.status == "completed"
    finally:
        await ctx.shutdown()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="deepseek")
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--workflow", action="store_true", help="also run the full demo workflow in Live mode")
    args = ap.parse_args()

    settings = Settings()
    ok = asyncio.run(smoke(settings, args.provider, args.model))
    if ok and args.workflow:
        ok = asyncio.run(workflow({}))
    print("\nRESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
