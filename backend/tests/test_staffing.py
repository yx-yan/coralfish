"""Manager self-staffing (ADR 0010): proposals in the plan, the staffing approval, temporary agents,
Keep, automatic staffing and unknown handles. The security checks are in test_security.py."""

from __future__ import annotations

from conftest import Harness, decide, pending, script_plan, start_goal

from app.services.context import normalize_limits

GOAL = "Design an EV aggregator study; bring in new agents if useful."


def task(key: str, assignee: str, deps: list[str] | None = None) -> dict:
    return {"key": key, "title": f"Task {key}", "description": "Do it.", "assignee": assignee,
            "depends_on": deps or []}  # fmt: skip


def proposal(handle: str, **extra) -> dict:
    return {"name": handle.title(), "handle": handle, "role": "researcher", "cli": "claude_code",
            "model": "haiku", "reason": f"{handle} work", **extra}  # fmt: skip


async def team(h: Harness, pid: str, archived: bool = False) -> dict[str, dict]:
    rows = await h.get(f"/api/projects/{pid}/agents{'?archived=true' if archived else ''}")
    return {a["handle"]: a for a in rows}


async def staffing(h: Harness, pid: str) -> dict:
    [a] = [x for x in await pending(h, pid) if x["kind"] == "staffing"]
    return a


async def tasks_of(h: Harness, pid: str, wid: str) -> dict[str, dict]:
    agents = {a["id"]: a["handle"] for a in await h.get(f"/api/projects/{pid}/agents?archived=true")}
    return {t["key"]: {**t, "handle": agents.get(t["assignee_id"])} for t in await h.get(f"/api/projects/{pid}/tasks")
            if t["workflow_id"] == wid}  # fmt: skip


async def notes(h: Harness, pid: str) -> list[str]:
    return [m["content"] for m in await h.get(f"/api/projects/{pid}/messages") if m["author_type"] == "system"]


async def test_the_demo_proposes_two_agents_and_waits_for_the_human(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid, GOAL)
    a = await staffing(h, pid)
    assert [p["handle"] for p in a["payload"]["proposals"]] == ["scout", "critic"]
    assert all(p["cli"] == "claude_code" for p in a["payload"]["proposals"])
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert (wf["status"], wf["phase"]) == ("waiting_approval", "staffing")
    assert await tasks_of(h, pid, wid) == {}  # tasks wait for the decision
    assert set(await team(h, pid)) == {"manager", "researcher", "engineer"}  # no approval, no agent


async def test_approving_a_subset_creates_only_those_agents(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid, GOAL)
    a = await staffing(h, pid)
    r = await h.post(
        f"/api/projects/{pid}/approvals/{a['id']}/decision", {"decision": "approve", "selection": ["scout"]}, 200
    )
    await h.idle()
    assert r.json()["payload"]["selected"] == ["scout"]
    agents = await team(h, pid)
    assert "critic" not in agents
    scout = agents["scout"]
    assert scout["temporary"] and scout["workflow_id"] == wid and scout["cli_model"] == "haiku"
    researcher = agents["researcher"]
    assert scout["role"] == "researcher" and scout["system_prompt"] == researcher["system_prompt"]
    assert scout["tools"] == researcher["tools"]  # the default tools, nothing more
    assert (await tasks_of(h, pid, wid))["T1"]["handle"] == "scout"
    assert any("@scout" in n and "Keep" in n for n in await notes(h, pid))


async def test_selection_must_name_proposed_agents(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid, GOAL)
    a = await staffing(h, pid)
    body = {"decision": "approve", "selection": ["manager"]}
    await h.post(f"/api/projects/{pid}/approvals/{a['id']}/decision", body, 400)
    assert (await staffing(h, pid))["status"] == "pending"


async def test_rejecting_reassigns_their_tasks_visibly(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid, GOAL)
    await decide(h, pid, (await staffing(h, pid))["id"], "reject")
    assert set(await team(h, pid)) == {"manager", "researcher", "engineer"}
    t1 = (await tasks_of(h, pid, wid))["T1"]
    assert t1["handle"] == "researcher"
    assert "T1 was for @scout, which was not added; given to @researcher." in await notes(h, pid)


async def test_request_changes_replans(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid, GOAL)
    await decide(h, pid, (await staffing(h, pid))["id"], "request_changes", "Only one new agent.")
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["revision"] == 1
    assert len([x for x in await pending(h, pid) if x["kind"] == "staffing"]) == 1  # asked again


async def test_temporary_agents_are_archived_when_the_workflow_ends_unless_kept(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid, GOAL)
    await decide(h, pid, (await staffing(h, pid))["id"], "approve")
    agents = await team(h, pid)
    kept = (await h.post(f"/api/projects/{pid}/agents/{agents['critic']['id']}/keep", None, 200)).json()
    assert not kept["temporary"] and kept["kept_at"]

    await h.post(f"/api/projects/{pid}/workflows/{wid}/cancel", None, 200)
    await h.idle()
    agents = await team(h, pid)
    assert "critic" in agents and "scout" not in agents
    scout = (await team(h, pid, archived=True))["scout"]
    assert scout["archived_at"] and not scout["enabled"]
    assert any("Temporary agents archived: @scout" in n for n in await notes(h, pid))
    assert scout["id"] not in {s["id"] for s in await h.get(f"/api/projects/{pid}/agents/status")}

    # Keep works on an archived temporary agent too: it comes back as a permanent member.
    back = (await h.post(f"/api/projects/{pid}/agents/{scout['id']}/keep", None, 200)).json()
    assert back["archived_at"] is None and back["enabled"] and not back["temporary"]


async def test_the_handle_stays_reserved_after_archiving(h: Harness, monkeypatch):
    pid = await h.project_id()
    wid = await start_goal(h, pid, GOAL)
    await decide(h, pid, (await staffing(h, pid))["id"], "approve", "")
    await h.post(f"/api/projects/{pid}/workflows/{wid}/cancel", None, 200)
    await h.idle()
    script_plan(monkeypatch, [{"tasks": [task("T1", "researcher")], "new_agents": [proposal("scout")]}])
    await start_goal(h, pid, "Another goal")
    assert not [x for x in await pending(h, pid) if x["kind"] == "staffing"]
    assert any("@scout is already used" in n for n in await notes(h, pid))


async def test_automatic_staffing_skips_the_approval_but_not_the_limits(h: Harness, monkeypatch):
    pid = await h.project_id()
    r = await h.client.patch(f"/api/projects/{pid}", json={"limits": {"auto_staffing": True, "team_max": 4}})
    assert r.status_code == 200, r.text
    plan = {"tasks": [task("T1", "scout"), task("T2", "critic")], "new_agents": [proposal("scout"), proposal("critic")]}
    script_plan(monkeypatch, [plan])
    wid = await start_goal(h, pid, "Plan it")
    assert not [x for x in await pending(h, pid) if x["kind"] == "staffing"]
    agents = await team(h, pid)
    assert agents["scout"]["temporary"] and "critic" not in agents  # one free slot only
    said = await notes(h, pid)
    assert any("Automatic staffing is on: added @scout" in n for n in said)
    assert any("@critic was not added: the team may grow by 1" in n for n in said)
    assert (await tasks_of(h, pid, wid))["T2"]["handle"] != "critic"


def test_staffing_limits_are_normalised():
    assert normalize_limits({"auto_staffing": True, "team_max": 8.0}) == {"auto_staffing": True, "team_max": 8}
    assert normalize_limits({"auto_staffing": 1, "team_max": True, "max_iterations": False}) == {}


async def test_an_unknown_handle_is_asked_again_once(h: Harness, monkeypatch):
    pid = await h.project_id()
    seen = script_plan(monkeypatch, [{"tasks": [task("T1", "ghost")]}, {"tasks": [task("T1", "engineer")]}])
    wid = await start_goal(h, pid, "Plan it")
    assert len(seen) == 2 and seen[1]["unknown_handles"] == ["ghost"]
    assert (await tasks_of(h, pid, wid))["T1"]["handle"] == "engineer"
    assert not any("does not exist" in n for n in await notes(h, pid))


async def test_a_repeated_unknown_handle_is_reassigned_with_a_note(h: Harness, monkeypatch):
    pid = await h.project_id()
    seen = script_plan(monkeypatch, [{"tasks": [task("T1", "ghost"), task("T2", "@Engineer")]}])
    wid = await start_goal(h, pid, "Plan it")
    assert len(seen) == 2  # one retry, no more
    tasks = await tasks_of(h, pid, wid)
    assert tasks["T1"]["handle"] == "researcher" and tasks["T2"]["handle"] == "engineer"
    assert "T1 was for @ghost, which does not exist; given to @researcher." in await notes(h, pid)
    activity = await h.get(f"/api/projects/{pid}/activity")
    assert any(e["type"] == "task.reassigned" for e in activity)


async def test_archived_agents_leave_the_roster(h: Harness, monkeypatch):
    pid = await h.project_id()
    extra = (await h.post(f"/api/projects/{pid}/agents", {"name": "Old Hand"}, 201)).json()
    await h.post(f"/api/projects/{pid}/messages", {"content": "Hi", "thread": extra["id"]}, 201)
    await h.idle()
    r = await h.client.delete(f"/api/projects/{pid}/agents/{extra['id']}")
    assert r.json()["result"] == "archived"
    seen = script_plan(monkeypatch, [{"tasks": [task("T1", "researcher")]}])
    await start_goal(h, pid, "Plan it")
    assert "old-hand" not in {a["handle"] for a in seen[0]["roster"]}
    assert seen[0]["staffing"]["slots"] == 6 - 3
