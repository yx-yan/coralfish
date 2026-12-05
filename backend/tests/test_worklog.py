"""The Agent focus work log (docs/redesign-v2.md 6.3, level 3)."""

from __future__ import annotations

from conftest import Harness, decide, pending, start_goal


async def worklog(h: Harness, pid: str, aid: str, **q) -> dict:
    query = "&".join(f"{k}={v}" for k, v in q.items())
    return await h.get(f"/api/projects/{pid}/agents/{aid}/worklog" + (f"?{query}" if query else ""))


async def roles(h: Harness, pid: str) -> dict[str, dict]:
    return {a["role"]: a for a in await h.get(f"/api/projects/{pid}/agents")}


async def test_an_agent_without_work_has_an_empty_log(h: Harness):
    pid = await h.project_id()
    log = await worklog(h, pid, (await roles(h, pid))["manager"]["id"])
    assert log == {"workflows": [], "workflow": None, "steps": []}


async def test_the_log_follows_a_workflow(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    [gate] = await pending(h, pid)
    r = await roles(h, pid)

    manager = await worklog(h, pid, r["manager"]["id"])
    assert manager["workflow"]["id"] == wid and manager["workflows"][0]["id"] == wid
    plan = manager["steps"][0]
    assert plan["kind"] == "plan" and plan["detail"]["type"] == "markdown" and plan["detail"]["text"]

    waiting = await worklog(h, pid, gate["agent_id"])
    steps = waiting["steps"]
    timed = [st["at"] for st in steps if st["at"]]
    assert timed == sorted(timed)
    assert all(st["at"] is None for st in steps[len(timed) :])  # still to do comes last
    [ask] = [st for st in steps if st["status"] == "needs"]
    assert ask["detail"]["approval_id"] == gate["id"] and ask["title"].startswith("Asked to write ")
    assert any(st["kind"] == "write" and st["title"].startswith("Finished") for st in steps)

    await decide(h, pid, gate["id"], "approve")
    steps = (await worklog(h, pid, gate["agent_id"]))["steps"]
    path = gate["payload"]["args"]["path"]
    [wrote] = [st for st in steps if st["title"] == f"Wrote {path}"]
    assert wrote["detail"]["exists"] and wrote["detail"]["preview"]
    assert not [st for st in steps if st["status"] == "needs" and st["detail"]["approval_id"] == gate["id"]]


async def test_the_log_is_scoped_to_the_project(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)
    manager = (await roles(h, pid))["manager"]["id"]
    other = (await h.post("/api/projects", {"name": "Other"}, 201)).json()["id"]
    r = await h.client.get(f"/api/projects/{other}/agents/{manager}/worklog")
    assert r.status_code == 404
    log = await worklog(h, pid, manager, workflow_id="wf_unknown")
    assert log["workflow"] is not None  # an unknown workflow falls back to the latest
