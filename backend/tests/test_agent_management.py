"""Agent management for the v2 studio (docs/redesign-v2.md 6.4): archive or delete, the model allowlist,
and creating an agent from the Agent sheet."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import Harness, pending, start_goal

from app.agents import CLI_CHOICES, cli_models, model_allowed


async def team(h: Harness, pid: str, archived: bool = False) -> dict[str, dict]:
    rows = await h.get(f"/api/projects/{pid}/agents{'?archived=true' if archived else ''}")
    return {a["handle"]: a for a in rows}


async def remove(h: Harness, pid: str, aid: str, status: int = 200) -> dict:
    r = await h.client.delete(f"/api/projects/{pid}/agents/{aid}")
    assert r.status_code == status, r.text
    return r.json()


# ---- allowlist ----------------------------------------------------------------------------------
async def test_settings_expose_the_model_allowlist(h: Harness):
    s = await h.get("/api/settings")
    assert set(s["cli_models"]) == set(CLI_CHOICES)
    claude = [m["id"] for m in s["cli_models"]["claude_code"]]
    assert {"opus", "sonnet", "haiku"} <= set(claude)
    assert all(m["label"] for ms in s["cli_models"].values() for m in ms)
    assert s["cli_models"]["manual"] == []


def test_model_allowed_checks_the_list_per_cli():
    assert model_allowed("claude_code", "sonnet")
    assert model_allowed("claude_code", None)  # the CLI's own default
    assert not model_allowed("codex_cli", "sonnet")  # another CLI's model
    assert not model_allowed("claude_code", "claude-made-up-9")
    assert not model_allowed("manual", "sonnet")


def test_a_broken_allowlist_file_allows_no_models(tmp_path: Path):
    bad = tmp_path / "cli_models.json"
    bad.write_text("{not json", encoding="utf-8")
    assert cli_models.__wrapped__(bad) == {c: [] for c in CLI_CHOICES}
    bad.write_text(json.dumps({"clis": {"claude_code": [{"id": "opus"}, {"label": "no id"}, "x"]}}), encoding="utf-8")
    assert cli_models.__wrapped__(bad)["claude_code"] == [{"id": "opus", "label": "opus"}]


async def test_a_free_model_id_still_passes_the_format_check(h: Harness):
    pid = await h.project_id()
    eng = (await team(h, pid))["engineer"]
    r = await h.client.patch(f"/api/projects/{pid}/agents/{eng['id']}", json={"cli_model": "gpt-next-preview"})
    assert r.status_code == 200 and r.json()["cli_model"] == "gpt-next-preview"
    r = await h.client.patch(f"/api/projects/{pid}/agents/{eng['id']}", json={"cli_model": "x; rm -rf /"})
    assert r.status_code == 400


# ---- create -------------------------------------------------------------------------------------
async def test_an_agent_from_the_sheet_needs_only_a_name(h: Harness):
    pid = await h.project_id()
    r = await h.post(
        f"/api/projects/{pid}/agents",
        {"name": "Data Scout", "cli": "claude_code", "cli_model": "haiku", "description": "Finds datasets."},
        201,
    )
    a = r.json()
    assert a["handle"] == "data-scout" and a["role"] == "custom" and a["cli_model"] == "haiku"
    assert a["provider"] == "deepseek" and a["model"]  # paid API mode only, off by default
    assert a["position"] == 3 and a["archived_at"] is None
    again = (await h.post(f"/api/projects/{pid}/agents", {"name": "Data Scout"}, 201)).json()
    assert again["handle"] == "data-scout-2"
    odd = (await h.post(f"/api/projects/{pid}/agents", {"name": "数据"}, 201)).json()
    assert odd["handle"] == "agent"
    await h.post(f"/api/projects/{pid}/agents", {"cli": "claude_code"}, 400)


async def test_positions_are_not_reused_after_an_archive(h: Harness):
    pid = await h.project_id()
    first = (await h.post(f"/api/projects/{pid}/agents", {"name": "One"}, 201)).json()
    await h.post(f"/api/projects/{pid}/messages", {"content": "Hi", "thread": first["id"]}, 201)
    await h.idle()
    assert (await remove(h, pid, first["id"]))["result"] == "archived"
    second = (await h.post(f"/api/projects/{pid}/agents", {"name": "Two"}, 201)).json()
    assert second["position"] == first["position"] + 1


# ---- archive / delete ---------------------------------------------------------------------------
async def test_an_agent_without_history_is_deleted(h: Harness):
    pid = await h.project_id()
    a = (await h.post(f"/api/projects/{pid}/agents", {"name": "Spare"}, 201)).json()
    assert await remove(h, pid, a["id"]) == {"id": a["id"], "result": "deleted"}
    assert "spare" not in await team(h, pid, archived=True)
    await remove(h, pid, a["id"], 404)


async def test_an_agent_with_history_is_archived_and_can_be_restored(h: Harness):
    pid = await h.project_id()
    a = (await h.post(f"/api/projects/{pid}/agents", {"name": "Critic", "cli": "claude_code"}, 201)).json()
    await h.post(f"/api/projects/{pid}/messages", {"content": "Hi", "thread": a["id"]}, 201)
    await h.idle()

    assert (await remove(h, pid, a["id"]))["result"] == "archived"
    assert "critic" not in await team(h, pid)
    kept = (await team(h, pid, archived=True))["critic"]
    assert kept["archived_at"] and not kept["enabled"]
    assert a["id"] not in {s["id"] for s in await h.get(f"/api/projects/{pid}/agents/status")}
    assert len(await h.get(f"/api/projects/{pid}/messages?thread={a['id']}")) == 2  # history kept
    await h.post(f"/api/projects/{pid}/messages", {"content": "Still there?", "thread": a["id"]}, 404)
    r = await h.client.patch(f"/api/projects/{pid}/agents/{a['id']}", json={"enabled": True})
    assert r.status_code == 409
    assert (await remove(h, pid, a["id"]))["result"] == "archived"  # idempotent

    back = (await h.post(f"/api/projects/{pid}/agents/{a['id']}/restore", None, 200)).json()
    assert back["archived_at"] is None and back["enabled"]
    assert "critic" in await team(h, pid)


async def test_the_last_manager_cannot_be_removed(h: Harness):
    pid = await h.project_id()
    mgr = (await team(h, pid))["manager"]
    r = await h.client.delete(f"/api/projects/{pid}/agents/{mgr['id']}")
    assert r.status_code == 409 and "manager" in r.json()["detail"]

    other = (await h.post(f"/api/projects/{pid}/agents", {"name": "Lead", "role": "manager"}, 201)).json()
    assert (await remove(h, pid, mgr["id"]))["result"] in ("archived", "deleted")
    await remove(h, pid, other["id"], 409)


async def test_an_agent_that_waits_for_the_human_cannot_be_removed(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)  # the demo stops at a gated file write
    [gate] = await pending(h, pid)
    r = await h.client.delete(f"/api/projects/{pid}/agents/{gate['agent_id']}")
    assert r.status_code == 409 and "waiting" in r.json()["detail"]
    assert gate["agent_id"] in {a["id"] for a in await h.get(f"/api/projects/{pid}/agents")}


async def test_removal_is_scoped_to_the_project(h: Harness):
    pid = await h.project_id()
    other = (await h.post("/api/projects", {"name": "Other"}, 201)).json()["id"]
    a = (await h.post(f"/api/projects/{pid}/agents", {"name": "Mine"}, 201)).json()
    await remove(h, other, a["id"], 404)
    await h.post(f"/api/projects/{other}/agents/{a['id']}/restore", None, 404)
    assert "mine" in await team(h, pid)
