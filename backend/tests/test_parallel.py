"""Independent tasks run in parallel (on different agents, up to max_parallel_tasks)."""

from __future__ import annotations

import asyncio

from conftest import Harness, pending, start_goal
from sqlalchemy import select

from app.models import Message, Task, Workflow
from app.orchestration.common import AgentCallFailed
from app.orchestration.prompts import Plan, PlannedTask, TaskResult, ToolCall


def script(h: Harness, plan: Plan, task_reply):
    """Replace plan and execute_task calls; `task_reply(key)` is awaited, so it can wait or fail."""
    original = h.ctx.engine._call
    log: list[tuple[str, str]] = []

    async def fake(**kw):
        if kw["purpose"] not in ("plan", "execute_task"):
            return await original(**kw)
        if kw["purpose"] == "plan":
            result = plan
        else:
            key = kw["prompt"].split("Your task (", 1)[1].split(")", 1)[0]
            log.append(("start", key))
            result = await task_reply(key)
            log.append(("end", key))
        with h.ctx.tx() as s:
            m = Message(
                project_id=kw["project_id"],
                workflow_id=kw["workflow_id"],
                author_type="agent",
                agent_id=kw["agent_id"],
                kind=kw["kind"],
                content="ok",
            )
            s.add(m)
            s.flush()
            if kw["purpose"] == "execute_task":
                wf = s.get(Workflow, kw["workflow_id"])
                wf.iterations += 1
            return "ok", result, m.id

    h.ctx.engine._call = fake  # type: ignore[method-assign]
    return log


def two_tasks(same_agent: bool = False, third_depends: bool = True) -> Plan:
    tasks = [
        PlannedTask(key="T1", title="Evidence", assignee="researcher"),
        PlannedTask(key="T2", title="Model", assignee="researcher" if same_agent else "engineer"),
    ]
    if third_depends:
        tasks.append(PlannedTask(key="T3", title="Design", assignee="engineer", depends_on=["T1", "T2"]))
    return Plan(tasks=tasks)


async def test_independent_tasks_on_different_agents_run_at_the_same_time(h: Harness):
    both = asyncio.Event()
    started: set[str] = set()

    async def reply(key):
        started.add(key)
        if {"T1", "T2"} <= started:
            both.set()
        if key in ("T1", "T2"):
            await asyncio.wait_for(both.wait(), 5)  # deadlocks (times out) if run one after another
        return TaskResult(summary=f"{key} done")

    pid = await h.project_id()
    log = script(h, two_tasks(), reply)
    wid = await start_goal(h, pid)
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"
    assert log[:2] == [("start", "T1"), ("start", "T2")]
    assert log.index(("start", "T3")) > max(log.index(("end", "T1")), log.index(("end", "T2")))
    summaries = [e["summary"] for e in await h.get(f"/api/projects/{pid}/activity")]
    assert "Running T1, T2 in parallel" in summaries


async def test_tasks_of_one_agent_and_a_limit_of_one_run_in_order(h: Harness):
    async def reply(key):
        await asyncio.sleep(0.05)
        return TaskResult(summary="ok")

    pid = await h.project_id()
    log = script(h, two_tasks(same_agent=True, third_depends=False), reply)
    await start_goal(h, pid)
    assert log == [("start", "T1"), ("end", "T1"), ("start", "T2"), ("end", "T2")]

    log.clear()
    r = await h.client.patch(f"/api/projects/{pid}", json={"limits": {"max_parallel_tasks": 1}})
    assert r.status_code == 200
    script(h, two_tasks(third_depends=False), reply)
    await start_goal(h, pid, goal="Second goal")
    # a fresh script replaced the log list; check through the activity log instead
    summaries = [e["summary"] for e in await h.get(f"/api/projects/{pid}/activity")]
    assert not any("in parallel" in x for x in summaries)


async def test_a_task_waiting_for_approval_does_not_hold_back_the_others(h: Harness):
    async def reply(key):
        if key == "T1":
            return TaskResult(
                summary="draft",
                tool_calls=[
                    ToolCall(tool="workspace.write_file", args={"path": "documents/a.md", "content": "x"}, reason="r")
                ],
            )
        await asyncio.sleep(0.05)
        return TaskResult(summary=f"{key} done")

    pid = await h.project_id()
    log = script(h, two_tasks(third_depends=False), reply)
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_approval" and wf["phase"] == "executing"
    with h.ctx.tx() as s:
        st = {t.key: t.status for t in s.scalars(select(Task).where(Task.workflow_id == wid))}
    assert st == {"T1": "waiting_approval", "T2": "completed"}
    [ap] = [a for a in await pending(h, pid) if a["kind"] == "tool"]
    await h.post(f"/api/projects/{pid}/approvals/{ap['id']}/decision", {"decision": "approve"}, 200)
    await h.idle()
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["phase"] == "awaiting_decision", wf
    assert ("start", "T2") in log


async def test_a_failing_task_keeps_its_siblings_results_and_retry_redoes_only_it(h: Harness):
    attempts = {"T1": 0}

    async def reply(key):
        if key == "T1":
            attempts["T1"] += 1
            if attempts["T1"] == 1:
                raise AgentCallFailed("T1 broke")
        await asyncio.sleep(0.05)
        return TaskResult(summary=f"{key} done")

    pid = await h.project_id()
    log = script(h, two_tasks(third_depends=False), reply)
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "failed" and "T1 broke" in wf["error"]
    with h.ctx.tx() as s:
        st = {t.key: (t.status, t.output) for t in s.scalars(select(Task).where(Task.workflow_id == wid))}
    assert st["T1"][0] == "failed" and st["T2"] == ("completed", "ok")  # the sibling finished and was saved
    await h.post(f"/api/projects/{pid}/workflows/{wid}/retry", {}, 200)
    await h.idle()
    assert [k for e, k in log if e == "start"].count("T2") == 1  # not redone
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["phase"] == "awaiting_decision"


async def test_parallel_calls_count_against_the_call_limit(h: Harness):
    async def reply(key):
        await asyncio.sleep(0.05)
        return TaskResult(summary="ok")

    pid = await h.project_id()
    r = await h.client.patch(f"/api/projects/{pid}", json={"limits": {"max_iterations": 2}})
    assert r.status_code == 200
    # Real calls (Mock provider) so the engine's own budget check runs: plan + one task fit, the
    # parallel sibling must not start a third call.
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "paused" and wf["iterations"] == 2, wf
