"""Conversation threads and agent status levels for the v2 studio (docs/redesign-v2.md 6.3, 6.5)."""

from __future__ import annotations

from conftest import Harness, decide, pending, start_goal
from fakes.replies import reply_for


async def agents_by_role(h: Harness, pid: str) -> dict[str, dict]:
    return {a["role"]: a for a in await h.get(f"/api/projects/{pid}/agents")}


async def say(h: Harness, pid: str, content: str, thread: str = "team", status: int = 201, **extra):
    r = await h.post(f"/api/projects/{pid}/messages", {"content": content, "thread": thread, **extra}, status)
    await h.idle()
    return r


async def test_a_direct_thread_is_answered_only_by_that_agent(h: Harness):
    pid = await h.project_id()
    eng = (await agents_by_role(h, pid))["reviewer"]
    await say(h, pid, "Why no battery wear in the reward?", eng["id"])
    direct = await h.get(f"/api/projects/{pid}/messages?thread={eng['id']}")
    assert [m["author_type"] for m in direct] == ["user", "agent"]
    assert direct[1]["agent_id"] == eng["id"] and direct[1]["thread"] == eng["id"]
    team = await h.get(f"/api/projects/{pid}/messages?thread=team")
    assert not [m for m in team if m["author_type"] != "system"]

    await say(h, pid, "Hello team")
    team = [m for m in await h.get(f"/api/projects/{pid}/messages?thread=team") if m["author_type"] != "system"]
    assert [m["author_type"] for m in team] == ["user", "agent"]
    assert all(m["thread"] == "team" for m in team)
    assert len(await h.get(f"/api/projects/{pid}/messages")) == len(direct) + len(
        await h.get(f"/api/projects/{pid}/messages?thread=team")
    )


async def test_threads_are_checked(h: Harness):
    pid = await h.project_id()
    eng = (await agents_by_role(h, pid))["reviewer"]
    await say(h, pid, "Build it", eng["id"], status=400, mode="goal")  # goals go to the team
    await say(h, pid, "Hi", "agt_doesnotexist", status=404)
    other = (await h.post("/api/projects", {"name": "Other"}, 201)).json()["id"]
    await say(h, other, "Hi", eng["id"], status=404)  # another project's agent
    r = await h.client.patch(f"/api/projects/{pid}/agents/{eng['id']}", json={"enabled": False})
    assert r.status_code == 200
    await say(h, pid, "Hi", eng["id"], status=404)  # disabled


async def test_a_relayed_reply_stays_in_its_thread(h: Harness):
    pid = await h.project_id()
    r = await h.client.patch(f"/api/projects/{pid}", json={"mode": "manual"})
    assert r.status_code == 200
    res = (await agents_by_role(h, pid))["researcher"]
    await say(h, pid, "Which paper first?", res["id"])
    [req] = await h.get(f"/api/projects/{pid}/manual?status=pending")
    await h.post(f"/api/projects/{pid}/manual/{req['id']}/reply", {"reply": reply_for("chat", "gemini-web")}, 200)
    await h.idle()
    direct = await h.get(f"/api/projects/{pid}/messages?thread={res['id']}")
    assert [m["content"] for m in direct if m["author_type"] == "agent"] == ["Hello from gemini-web."]


async def test_status_follows_a_workflow(h: Harness):
    pid = await h.project_id()
    status = {s["id"]: s for s in await h.get(f"/api/projects/{pid}/agents/status")}
    assert {s["status"] for s in status.values()} == {"idle"}
    assert all(s["segments"] == [] and s["now"] is None for s in status.values())

    await start_goal(h, pid)  # the demo stops at a gated file write
    [gate] = await pending(h, pid)
    status = {s["id"]: s for s in await h.get(f"/api/projects/{pid}/agents/status")}
    waiting = status[gate["agent_id"]]
    assert waiting["status"] == "needs"
    assert waiting["now"] == f"Write {gate['payload']['args']['path']}"  # not the raw tool call
    assert "live" in waiting["segments"]  # its task waits for the approval
    others = [s for aid, s in status.items() if aid != gate["agent_id"]]
    assert all(s["status"] != "needs" for s in others)
    finished = [s for s in status.values() if "done" in s["segments"]]
    assert finished and all(s["last"] and " · " in s["last"]["text"] for s in finished)
    assert all(not s["last"]["text"].startswith(("*", ">")) for s in status.values() if s["last"])

    await decide(h, pid, gate["id"], "approve")
    status = {s["id"]: s for s in await h.get(f"/api/projects/{pid}/agents/status")}
    assert status[gate["agent_id"]]["status"] != "needs" or (await pending(h, pid))
    for s in status.values():
        assert set(s["segments"]) <= {"done", "live", "todo", "stopped"}
