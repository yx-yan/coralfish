"""Restart recovery, provider failures, retries and execution limits."""

from __future__ import annotations

from conftest import Harness, decide, pending, start_goal
from sqlalchemy import select

from app.models import Task, Workflow


async def test_approval_survives_restart_and_resumes(tmp_path):
    async with Harness(tmp_path) as h:
        pid = await h.project_id()
        wid = await start_goal(h, pid)
        [req] = await pending(h, pid)

    # A brand-new process: same database and workspace, nothing in memory.
    async with Harness(tmp_path) as h2:
        assert (await h2.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"
        [same] = await pending(h2, pid)
        assert same["id"] == req["id"]
        await decide(h2, pid, req["id"], "approve")
        [decision] = await pending(h2, pid)
        await decide(h2, pid, decision["id"], "approve")
        wf = await h2.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "completed"
        tasks = await h2.get(f"/api/projects/{pid}/tasks?workflow_id={wid}")
        assert all(t["status"] == "completed" for t in tasks)


async def test_running_workflow_resumes_after_restart(tmp_path):
    async with Harness(tmp_path) as h:
        pid = await h.project_id()
        # Simulate a crash right after the workflow was created, before any step ran.
        with h.ctx.tx() as s:
            wf = Workflow(project_id=pid, goal="Survey demand response programmes", limits={})
            s.add(wf)
            s.flush()
            wid = wf.id
    async with Harness(tmp_path) as h2:
        await h2.idle()
        wf = await h2.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval"
        activity = await h2.get(f"/api/projects/{pid}/activity")
        assert any(e["type"] == "workflow.recovered" for e in activity)


async def _set_model(h: Harness, pid: str, handle: str, model: str):
    agents = await h.get(f"/api/projects/{pid}/agents")
    aid = next(a["id"] for a in agents if a["handle"] == handle)
    r = await h.client.patch(f"/api/projects/{pid}/agents/{aid}", json={"model": model})
    assert r.status_code == 200, r.text


async def test_provider_failure_fails_safely_and_can_be_retried(h: Harness):
    pid = await h.project_id()
    await _set_model(h, pid, "manager", "mock-fail")
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "failed"
    assert "Simulated provider failure" in wf["error"]
    assert wf["iterations"] == 3  # first attempt + retry_limit (2)
    msgs = await h.get(f"/api/projects/{pid}/messages")
    assert any(m["status"] == "error" for m in msgs)
    assert sum(1 for e in await h.get(f"/api/projects/{pid}/activity") if e["type"] == "model.retry") == 2
    agents = await h.get(f"/api/projects/{pid}/agents")
    assert all(a["status"] == "idle" for a in agents)

    await _set_model(h, pid, "manager", "deepseek-v4-pro")
    await h.post(f"/api/projects/{pid}/workflows/{wid}/retry", status=200)
    await h.idle()
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"


async def test_task_failure_marks_task_failed(h: Harness):
    pid = await h.project_id()
    await _set_model(h, pid, "researcher", "mock-fail")
    wid = await start_goal(h, pid)
    tasks = await h.get(f"/api/projects/{pid}/tasks?workflow_id={wid}")
    assert tasks[0]["status"] == "failed" and tasks[0]["error"]
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "failed"


async def test_transient_failure_is_retried(h: Harness):
    pid = await h.project_id()
    await _set_model(h, pid, "manager", "mock-flaky")
    wid = await start_goal(h, pid)
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"


async def test_iteration_limit_pauses_workflow(h: Harness):
    pid = await h.project_id()
    r = await h.client.patch(f"/api/projects/{pid}", json={"limits": {"max_iterations": 2}})
    assert r.status_code == 200
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "paused"
    assert "limit of 2 model calls" in wf["error"]
    assert wf["iterations"] == 2
    assert not [t for t in await h.get(f"/api/projects/{pid}/tasks") if t["status"] == "in_progress"]

    r = await h.client.patch(f"/api/projects/{pid}/workflows/{wid}", json={"limits": {"max_iterations": 20}})
    assert r.status_code == 200
    await h.post(f"/api/projects/{pid}/workflows/{wid}/resume", status=200)
    await h.idle()
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"


async def test_timeout_limit_pauses_workflow(h: Harness):
    pid = await h.project_id()
    await h.client.patch(f"/api/projects/{pid}", json={"limits": {"timeout_s": 0.000001}})
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "paused" and "time limit" in wf["error"]


async def test_revision_limit(h: Harness):
    pid = await h.project_id()
    await h.client.patch(f"/api/projects/{pid}", json={"limits": {"max_revisions": 1}})
    wid = await start_goal(h, pid)
    for note in ("first change", "second change"):
        for a in await pending(h, pid):
            if a["kind"] == "tool":
                await decide(h, pid, a["id"], "approve")
        [d] = [a for a in await pending(h, pid) if a["kind"] == "decision"]
        await decide(h, pid, d["id"], "request_changes", note)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "paused" and "re-plans" in wf["error"]
    with h.ctx.tx() as s:
        assert s.scalars(select(Workflow)).first().revision == 2


async def test_a_blocked_task_runs_once_its_dependency_succeeds_on_retry(tmp_path):
    async with Harness(tmp_path) as h:
        pid = await h.project_id()
        await _set_model(h, pid, "researcher", "mock-fail")
        wid = await start_goal(h, pid)
        with h.ctx.tx() as s:
            first, *_ = tasks = list(s.scalars(select(Task).where(Task.workflow_id == wid).order_by(Task.created_at)))
            assert first.status == "failed" and any(first.id in t.depends_on for t in tasks)
            s.get(Workflow, wid).status = "running"  # the app stopped before it recorded the failure
    async with Harness(tmp_path) as h2:
        await h2.idle()
        tasks = await h2.get(f"/api/projects/{pid}/tasks?workflow_id={wid}")
        assert "blocked" in {t["status"] for t in tasks}
        await _set_model(h2, pid, "researcher", "deepseek-v4-pro")
        await h2.post(f"/api/projects/{pid}/workflows/{wid}/retry", status=200)
        await h2.idle()
        assert (await h2.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"
