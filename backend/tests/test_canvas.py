"""The project canvas (ADR 0009 section 4): auto-placement, views, versioned updates, hand edits."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from conftest import Harness, decide, pending, start_goal

from app.services import canvas as canvas_service


async def get_canvas(h: Harness, pid: str) -> dict:
    return await h.get(f"/api/projects/{pid}/canvas")


def overlapping(cards: dict) -> list[tuple[str, str]]:
    out = []
    items = [(k, c) for k, c in cards.items()]
    for i, (a, ca) in enumerate(items):
        for b, cb in items[i + 1 :]:
            if ca["board"] != cb["board"]:
                continue
            if (
                ca["x"] < cb["x"] + cb["w"]
                and ca["x"] + ca["w"] > cb["x"]
                and ca["y"] < cb["y"] + cb["h"]
                and ca["y"] + ca["h"] > cb["y"]
            ):
                out.append((a, b))
    return out


async def test_work_lands_on_the_canvas(h: Harness):
    pid = await h.project_id()
    assert (await get_canvas(h, pid))["canvas"]["cards"] == {}
    wid = await start_goal(h, pid)
    [gate] = await pending(h, pid)
    data = await get_canvas(h, pid)
    cards, views = data["canvas"]["cards"], data["views"]
    by_ref = {c["ref"]: cid for cid, c in cards.items()}
    goal = by_ref[f"workflow:{wid}"]
    assert views[goal]["title"] and views[goal]["status"] == "waiting_approval"
    tasks = [cid for cid, c in cards.items() if c["kind"] == "task"]
    assert tasks and all(views[t]["key"].startswith("T") for t in tasks)
    assert {"from": goal, "to": tasks[0]} in data["canvas"]["edges"]
    approval = by_ref[f"approval:{gate['id']}"]
    assert views[approval]["status"] == "pending" and views[approval]["id"] == gate["id"]
    assert any(e["to"] == approval for e in data["canvas"]["edges"])
    assert not overlapping(cards)

    # The cursor of the waiting agent points at the approval card.
    status = {s["id"]: s for s in await h.get(f"/api/projects/{pid}/agents/status")}
    assert status[gate["agent_id"]]["focus"] == f"approval:{gate['id']}"

    await decide(h, pid, gate["id"], "approve")
    data = await get_canvas(h, pid)
    files = [cid for cid, c in data["canvas"]["cards"].items() if c["kind"] == "file"]
    assert files and all(not data["views"][f].get("missing") for f in files)
    assert not overlapping(data["canvas"]["cards"])


async def test_moves_are_versioned_and_checked(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)
    data = await get_canvas(h, pid)
    canvas, version = data["canvas"], data["version"]
    cid = next(iter(canvas["cards"]))
    moved = copy.deepcopy(canvas)
    moved["cards"][cid]["x"] += 500
    r = await h.client.put(f"/api/projects/{pid}/canvas", json={"version": version, "canvas": moved})
    assert r.status_code == 200, r.text
    assert (await get_canvas(h, pid))["canvas"]["cards"][cid]["x"] == canvas["cards"][cid]["x"] + 500
    stale = await h.client.put(f"/api/projects/{pid}/canvas", json={"version": version, "canvas": moved})
    assert stale.status_code == 409

    version = r.json()["version"]
    bad = [
        {**moved, "cards": {**moved["cards"], cid: {**moved["cards"][cid], "kind": "script"}}},
        {**moved, "cards": {**moved["cards"], cid: {**moved["cards"][cid], "x": "far"}}},
        {**moved, "cards": {**moved["cards"], cid: {**moved["cards"][cid], "board": "nowhere"}}},
        {
            **moved,
            "boards": {**moved["boards"], "a": {"title": "A", "parent": "b"}, "b": {"title": "B", "parent": "a"}},
        },
        {**moved, "v": 2},
    ]
    for body in bad:
        r = await h.client.put(f"/api/projects/{pid}/canvas", json={"version": version, "canvas": body})
        assert r.status_code == 400, body


async def test_removed_cards_stay_removed(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    data = await get_canvas(h, pid)
    canvas = data["canvas"]
    goal = next(cid for cid, c in canvas["cards"].items() if c["ref"] == f"workflow:{wid}")
    canvas["cards"].pop(goal)
    canvas["edges"] = [e for e in canvas["edges"] if goal not in (e["from"], e["to"])]
    canvas["hidden"].append(f"workflow:{wid}")
    r = await h.client.put(f"/api/projects/{pid}/canvas", json={"version": data["version"], "canvas": canvas})
    assert r.status_code == 200
    h.ctx.sync_canvas(pid)
    [gate] = await pending(h, pid)
    await decide(h, pid, gate["id"], "approve")  # more events, more syncs
    refs = {c["ref"] for c in (await get_canvas(h, pid))["canvas"]["cards"].values()}
    assert f"workflow:{wid}" not in refs


async def test_boards_nest(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)
    data = await get_canvas(h, pid)
    canvas = data["canvas"]
    cid = next(iter(canvas["cards"]))
    canvas["boards"]["b_data"] = {"title": "Datasets", "parent": "root"}
    canvas["cards"]["c_board"] = {
        "kind": "board",
        "board": "root",
        "ref": "board:b_data",
        "x": 2000,
        "y": 0,
        "w": 260,
        "h": 170,
    }
    canvas["cards"][cid]["board"] = "b_data"
    r = await h.client.put(f"/api/projects/{pid}/canvas", json={"version": data["version"], "canvas": canvas})
    assert r.status_code == 200, r.text
    views = (await get_canvas(h, pid))["views"]
    assert views["c_board"] == {"title": "Datasets", "count": 1}


async def test_an_invalid_hand_edit_is_kept_safe(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)
    good = await get_canvas(h, pid)
    folder = Path((await h.get(f"/api/projects/{pid}"))["folder"]["path"])
    (folder / "canvas.json").write_text("{ broken")
    data = await get_canvas(h, pid)
    assert data["error"] and data["canvas"] == good["canvas"]
    [gate] = await pending(h, pid)
    await decide(h, pid, gate["id"], "approve")  # syncs must not overwrite the hand edit
    assert (folder / "canvas.json").read_text() == "{ broken"
    r = await h.client.put(f"/api/projects/{pid}/canvas", json={"version": data["version"], "canvas": good["canvas"]})
    assert r.status_code == 409


async def test_views_never_reach_another_project(h: Harness):
    pid = await h.project_id()
    await start_goal(h, pid)
    task_ref = next(c["ref"] for c in (await get_canvas(h, pid))["canvas"]["cards"].values() if c["kind"] == "task")
    other = (await h.post("/api/projects", {"name": "Other"}, 201)).json()["id"]
    data = await get_canvas(h, other)
    canvas = data["canvas"]
    canvas["cards"]["c_x"] = {"kind": "task", "board": "root", "ref": task_ref, "x": 0, "y": 0, "w": 10, "h": 10}
    canvas["cards"]["c_f"] = {
        "kind": "file",
        "board": "root",
        "ref": "file:../../etc/passwd",
        "x": 50,
        "y": 0,
        "w": 10,
        "h": 10,
    }
    r = await h.client.put(f"/api/projects/{other}/canvas", json={"version": data["version"], "canvas": canvas})
    assert r.status_code == 200
    views = (await get_canvas(h, other))["views"]
    assert views["c_x"] == {"missing": True} and views["c_f"] == {"missing": True}


async def test_a_symlinked_canvas_is_refused(h: Harness, tmp_path: Path):
    p = (await h.post("/api/projects", {"name": "Linked"}, 201)).json()
    folder = Path(p["folder"]["path"])
    (folder / "canvas.json").unlink()
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(json.dumps(canvas_service.empty()))
    os.symlink(elsewhere, folder / "canvas.json")
    r = await h.client.get(f"/api/projects/{p['id']}/canvas")
    assert r.status_code == 409


def test_placement_finds_free_slots():
    cards: dict = {}
    for i in range(30):
        cards[f"g{i}"] = {"kind": "goal", "board": "root"} | canvas_service.place(cards, "goal", None)
    anchor = cards["g0"]
    for i in range(30):
        cards[f"t{i}"] = {"kind": "task", "board": "root"} | canvas_service.place(cards, "task", anchor)
    assert not overlapping(cards)
