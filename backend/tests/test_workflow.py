"""End-to-end orchestration in Mock mode: planning, delegation, approval gates, resume, report."""

from __future__ import annotations

from conftest import Harness, decide, pending, start_goal


async def test_demo_flow_creates_tasks_pauses_and_completes(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)

    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_approval"

    tasks = await h.get(f"/api/projects/{pid}/tasks?workflow_id={wid}")
    assert [t["key"] for t in tasks] == ["T1", "T2", "T3"]
    agents = {a["id"]: a["handle"] for a in await h.get(f"/api/projects/{pid}/agents")}
    assert agents[tasks[0]["assignee_id"]] == "researcher"
    assert agents[tasks[1]["assignee_id"]] == "engineer"
    assert tasks[2]["depends_on"] == [tasks[0]["id"], tasks[1]["id"]]
    for t in tasks:
        for field in ("title", "description", "priority", "acceptance_criteria", "created_at", "updated_at"):
            assert t[field]

    # T1 ran and auto-wrote its draft note; T2 wants to write a formal document and is gated.
    assert tasks[0]["status"] == "completed"
    assert tasks[1]["status"] == "waiting_approval"
    assert tasks[2]["status"] == "backlog"
    ws = h.ctx.workspace(pid)
    assert ws.exists("literature/evidence_plan.md")
    assert not ws.exists("documents/problem_formulation.md")

    [tool_req] = await pending(h, pid)
    assert tool_req["kind"] == "tool" and tool_req["task_id"] == tasks[1]["id"]
    for field in ("proposed_action", "reason", "alternatives", "expected_outcome", "risk", "agent_id"):
        assert tool_req[field]

    await decide(h, pid, tool_req["id"], "approve")
    assert ws.exists("documents/problem_formulation.md")

    [decision] = await pending(h, pid)
    assert decision["kind"] == "decision"
    assert decision["estimated_cost"]
    tasks = await h.get(f"/api/projects/{pid}/tasks?workflow_id={wid}")
    assert all(t["status"] == "completed" for t in tasks)

    await decide(h, pid, decision["id"], "approve", "Looks good.")
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "completed" and wf["phase"] == "done"
    assert wf["report_path"] and ws.exists(wf["report_path"])
    assert "synthetic" in ws.read_text(wf["report_path"])[0].lower()

    kinds = [m["kind"] for m in await h.get(f"/api/projects/{pid}/messages")]
    for k in ("goal", "plan", "task_output", "review", "proposal", "report", "event"):
        assert k in kinds
    msgs = [m for m in await h.get(f"/api/projects/{pid}/messages") if m["author_type"] == "agent"]
    assert msgs and all(m["simulated"] for m in msgs)
    assert all(m["status"] == "complete" for m in msgs)

    memory = await h.get(f"/api/projects/{pid}/memory?kind=decision")
    assert memory[0]["status"] == "confirmed"
    findings = await h.get(f"/api/projects/{pid}/memory?kind=finding")
    assert findings and all(m["status"] != "confirmed" for m in findings)
    assert any(f["path"].startswith("decisions/") for f in await h.get(f"/api/projects/{pid}/files"))

    dash = await h.get(f"/api/projects/{pid}/dashboard")
    assert dash["usage"]["calls"] == dash["usage"]["simulated_calls"] > 0
    assert dash["usage"]["tokens_in"] is None and dash["usage"]["cost_usd"] is None  # unavailable, not 0

    detail = await h.get(f"/api/projects/{pid}/tasks/{tasks[1]['id']}")
    assert any(log["type"] == "tool.executed" for log in detail["logs"])


async def test_rejected_tool_call_is_never_executed(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    [req] = await pending(h, pid)
    await decide(h, pid, req["id"], "reject", "Keep drafts out of documents/.")
    ws = h.ctx.workspace(pid)
    assert not ws.exists("documents/problem_formulation.md")
    task = await h.get(f"/api/projects/{pid}/tasks/{req['task_id']}")
    assert task["status"] == "completed"
    assert task["output_data"]["tool_calls"][0]["state"] == "rejected"
    # The workflow continued to the decision gate.
    [decision] = await pending(h, pid)
    assert decision["kind"] == "decision"
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"


async def test_request_changes_on_tool_reruns_the_task(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)
    [req] = await pending(h, pid)
    await decide(h, pid, req["id"], "request_changes", "Add zonal network limits.")
    task = await h.get(f"/api/projects/{pid}/tasks/{req['task_id']}")
    assert task["status"] == "completed"
    assert task["attempts"] == 2
    # The rerun did not ask to write the formal document again, so the next gate is the decision.
    [decision] = await pending(h, pid)
    assert decision["kind"] == "decision"


async def test_rejecting_the_decision_closes_the_workflow(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    [req] = await pending(h, pid)
    await decide(h, pid, req["id"], "approve")
    [decision] = await pending(h, pid)
    await decide(h, pid, decision["id"], "reject", "Not this direction.")
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "cancelled" and wf["report_path"] is None
    assert not [f for f in await h.get(f"/api/projects/{pid}/files") if f["path"].startswith("reports/")]


async def test_request_changes_on_decision_replans(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    [req] = await pending(h, pid)
    await decide(h, pid, req["id"], "approve")
    [decision] = await pending(h, pid)
    await decide(h, pid, decision["id"], "request_changes", "Compare against SAC as well.")

    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["revision"] == 1
    tasks = await h.get(f"/api/projects/{pid}/tasks?workflow_id={wid}")
    assert {t["revision"] for t in tasks} == {0, 1}
    assert len([t for t in tasks if t["revision"] == 1]) == 3
    plans = [m for m in await h.get(f"/api/projects/{pid}/messages") if m["kind"] == "plan"]
    assert len(plans) == 2 and "SAC" in plans[-1]["content"]
    [new_decision] = await pending(h, pid)
    assert new_decision["id"] != decision["id"]
    await decide(h, pid, new_decision["id"], "approve")
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "completed"


async def test_request_changes_needs_a_note_and_decisions_are_final(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)
    [req] = await pending(h, pid)
    await decide(h, pid, req["id"], "request_changes", "", status=400)
    await decide(h, pid, req["id"], "approve")
    await decide(h, pid, req["id"], "reject", status=409)


async def test_pause_resume_and_cancel(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    # waiting_approval cannot be paused; cancel closes it and expires the approval
    await h.post(f"/api/projects/{pid}/workflows/{wid}/pause", status=409)
    await h.post(f"/api/projects/{pid}/workflows/{wid}/cancel", status=200)
    assert not await pending(h, pid)
    tasks = await h.get(f"/api/projects/{pid}/tasks?workflow_id={wid}")
    assert {t["status"] for t in tasks} <= {"completed", "cancelled"}


async def test_pause_while_running_then_resume(tmp_path):
    async with Harness(tmp_path, RESEARCHOS_MOCK_DELAY_MS="5") as h:
        pid = await h.project_id()
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Study battery ageing", "mode": "goal"}, 201)
        wid = r.json()["workflow"]["id"]
        import asyncio

        await asyncio.sleep(0.05)
        await h.post(f"/api/projects/{pid}/workflows/{wid}/pause", status=200)
        await h.idle()
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "paused"
        assert not [t for t in await h.get(f"/api/projects/{pid}/tasks") if t["status"] == "in_progress"]
        await h.post(f"/api/projects/{pid}/workflows/{wid}/resume", status=200)
        await h.idle()
        assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"
