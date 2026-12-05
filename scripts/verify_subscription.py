#!/usr/bin/env python3
"""Verify the subscription CLIs on this machine with real, minimal calls. No API key is used.

    backend/.venv/bin/python scripts/verify_subscription.py              # detect + probe each allowed CLI
    backend/.venv/bin/python scripts/verify_subscription.py --workflow   # plus the full demo workflow
    backend/.venv/bin/python scripts/verify_subscription.py --workflow --cli codex_cli \
        --manager-model "" --model "" --confirm-extra-usage                # Codex on the plan's default model
    backend/.venv/bin/python scripts/verify_subscription.py --workflow --cli team \
        --confirm-extra-usage                                              # default cross-vendor team
    ... --workflow --cli team --confirm-extra-usage --goal "..."           # another goal, e.g. to check
                                                                           # that independent tasks run in parallel

Each probe and every workflow call runs the vendor's own CLI under the login you created with it,
so it uses a little of your plan's limits. The workflow uses a throwaway data directory, puts every
agent on --cli (or keeps the default cross-vendor team's CLIs and models with --cli team: manager on
Claude Code, researcher on Antigravity CLI, reviewer on Codex), auto-approves the gates and stops at
15 calls. A CLI that does not report its extra-usage status (Codex) stays disabled until you pass
--confirm-extra-usage, which records that you checked your plan settings and no extra credits will be
bought or spent. Results go in docs/provider-compatibility.md only after a real run.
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

from app.agents import DEMO_GOAL, effective_cli  # noqa: E402
from app.config import Settings  # noqa: E402
from app.models import ActivityEvent, Agent, Approval, Message, ModelCall, Project, Task, Workflow  # noqa: E402


def show(adapters: list[dict]) -> None:
    for a in adapters:
        q = a["quota"]
        quota = "Unknown"
        if q:
            wins = ", ".join(
                f"{k} {round(v['utilization'] * 100)}%" for k, v in q["windows"].items() if v["utilization"] is not None
            )
            quota = f"{q['status']} ({wins}); extra usage: {q['overage_status']}"
        print(f"- {a['label']}: installed={a['installed']} version={a['version']!r}")
        print(
            f"    auth: logged_in={a['auth']['logged_in']} method={a['auth']['method']} billing={a['auth']['billing']}"
        )
        print(f"    compliance: {a['compliance']['verdict']}   probe: {a['probe']}")
        print(f"    quota: {quota}")
        print(f"    enabled: {a['enabled']}  {a['reason']}")


async def run(args: argparse.Namespace) -> bool:
    from app.services.context import AppContext

    data = Path(tempfile.mkdtemp(prefix="researchos-sub-"))
    settings = Settings(RESEARCHOS_DATA_DIR=str(data), RESEARCHOS_MOCK_DELAY_MS="0")
    ctx = AppContext(settings)
    await ctx.startup()
    try:
        print("== Detection")
        show(await ctx.gateway.status(force=True))
        print("\n== Probes (one real minimal call each)")
        passed = []
        for a in await ctx.gateway.status():
            if a["installed"] and a["compliance"]["verdict"] == "allowed":
                r = await ctx.gateway.probe(a["id"])
                print(f"- {a['id']}: ok={r['ok']} {r['detail']}")
                if r["ok"]:
                    passed.append(a["id"])
            else:
                print(f"- {a['id']}: skipped ({'not installed' if not a['installed'] else a['compliance']['verdict']})")
        print()
        show(await ctx.gateway.status())
        if not args.workflow:
            return bool(passed)
        with ctx.tx() as s:
            project = s.scalars(select(Project)).first()
            pid = project.id
            team = {
                a.handle: effective_cli(a.cli, a.role) for a in s.scalars(select(Agent).where(Agent.project_id == pid))
            }
        clis = sorted(set(team.values())) if args.cli == "team" else [args.cli]
        for cli in clis:
            if cli not in passed:
                print(f"\n{cli} did not pass its probe; the workflow was not started.")
                return False
            # Only CLIs that do not report their extra-usage state (Codex) need the human's confirmation.
            if args.confirm_extra_usage and not ctx.gateway.billing_confirmed(cli):
                ctx.gateway.acknowledge_extra_usage(cli, True)
                print(f"\nExtra usage confirmed for {cli} by --confirm-extra-usage.")
        gateway = {a["id"]: a for a in await ctx.gateway.status()}
        for cli in clis:
            if not gateway[cli]["enabled"]:
                print(f"\n{cli} is not enabled: {gateway[cli]['reason']}\nThe workflow was not started.")
                return False

        with ctx.tx() as s:
            project = s.get(Project, pid)
            project.mode = "subscription"
            project.limits = {**project.limits, "max_iterations": 15}
            for a in s.scalars(select(Agent).where(Agent.project_id == pid)):
                if args.cli != "team":
                    a.cli = args.cli
                    a.cli_model = args.manager_model if a.role == "manager" else args.model
                a.cli = effective_cli(a.cli, a.role)
            lineup = ", ".join(
                f"@{a.handle} on {a.cli} ({a.cli_model or 'default model'})"
                for a in s.scalars(select(Agent).where(Agent.project_id == pid))
            )
        print(f"\n== Demo workflow in Subscription mode: {lineup}")
        wid = ctx.engine.post_message(pid, args.goal or DEMO_GOAL, "goal")["workflow"]["id"]
        t0 = time.monotonic()
        for _ in range(6):
            await ctx.engine.idle(timeout=1800)
            with ctx.tx() as s:
                wf = s.get(Workflow, wid)
                gates = [
                    (a.id, a.kind, a.title)
                    for a in s.scalars(
                        select(Approval).where(Approval.workflow_id == wid, Approval.status == "pending")
                    )
                ]
                status = wf.status
            if status != "waiting_approval":
                break
            for aid, kind, title in gates:
                print(f"[gate] [{kind}] {title} -> approve")
                ctx.engine.decide(pid, aid, "approve", "Approved by verify_subscription.py")
        await ctx.engine.idle(timeout=1800)

        with ctx.tx() as s:
            wf = s.get(Workflow, wid)
            calls = s.scalars(select(ModelCall).where(ModelCall.workflow_id == wid).order_by(ModelCall.id)).all()
            agents = {a.id: a.handle for a in s.scalars(select(Agent))}
            tasks = s.scalars(select(Task).where(Task.workflow_id == wid).order_by(Task.created_at)).all()
            print(f"\nstatus={wf.status} phase={wf.phase} in {time.monotonic() - t0:.0f}s")
            if wf.error:
                print(f"error: {wf.error}")
            for t in tasks:
                who = agents.get(t.assignee_id or "", "?")
                deps = [d.key for d in tasks if d.id in t.depends_on]
                print(f"task {t.key} @{who} depends_on={deps} status={t.status}: {t.title}")
            for c in calls:
                err = f"  ERROR: {c.error}" if c.error else ""
                print(
                    f"call {c.purpose:<13} @{agents.get(c.agent_id, '?'):<11} {c.model:<14} billing={c.billing} "
                    f"in={c.tokens_in} out={c.tokens_out} {c.duration_ms / 1000:.1f}s session={c.session_id}{err}"
                )
            print(f"calls: {len(calls)}, failed: {sum(not c.ok for c in calls)}, report: {wf.report_path}")
            # Parallel tasks: the batches the engine logged, and task calls whose run times overlapped.
            # A call's row is written when it ends, so it started duration_ms earlier.
            batches = s.scalars(
                select(ActivityEvent).where(ActivityEvent.workflow_id == wid, ActivityEvent.type == "tasks.parallel")
            ).all()
            for b in batches:
                print(f"parallel batch: {b.summary}")
            keys = {t.id: t.key for t in tasks}
            spans = [
                (c.created_at.timestamp() - c.duration_ms / 1000, c.created_at.timestamp(), keys.get(c.task_id, "?"))
                for c in calls
                if c.purpose in ("execute_task", "code_task")
            ]
            for i, (s1, e1, k1) in enumerate(spans):
                for s2, e2, k2 in spans[i + 1 :]:
                    overlap = min(e1, e2) - max(s1, s2)
                    if overlap > 0 and k1 != k2:
                        print(f"overlap: {k1} and {k2} ran at the same time for {overlap:.1f}s")
            if not batches:
                print("parallel batch: none (the plan had no independent tasks on different agents)")
            msgs = s.scalars(select(Message).where(Message.workflow_id == wid, Message.kind == "review")).all()
            for m in msgs:
                print(f"\nreview excerpt: {m.content[:400]!r}")
            print(f"data dir: {data}")
        print()
        show(await ctx.gateway.status())
        return wf.status == "completed"
    finally:
        await ctx.shutdown()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workflow", action="store_true")
    ap.add_argument("--goal", default="", help="goal for --workflow instead of the demo goal")
    ap.add_argument(
        "--cli", default="claude_code", choices=["claude_code", "codex_cli", "gemini_cli", "antigravity_cli", "team"]
    )
    ap.add_argument("--manager-model", default="sonnet", help="CLI model alias for the manager (ignored with team)")
    ap.add_argument("--model", default="haiku", help="CLI model alias for the other agents (ignored with team)")
    ap.add_argument(
        "--confirm-extra-usage",
        action="store_true",
        help="you checked the plans: no automatic top-up and no purchased credits that the CLIs used could spend",
    )
    ok = asyncio.run(run(ap.parse_args()))
    print("\nRESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
