"""Autopilot (ADR 0012): a completion check after review re-plans by itself until the goal is done, the
rounds run out or a round makes no progress; the human still makes the final decision."""

from __future__ import annotations

import json

import pytest
from conftest import Harness, decide, pending
from sqlalchemy import select
from test_rework import record_prompts, scripted_reviews, state

from app.agents import DEMO_GOAL
from app.models import Agent, Message, Task
from app.orchestration.judge import judge_for
from app.providers import mock


def scripted_judge(monkeypatch: pytest.MonkeyPatch, verdicts: list[dict]) -> list[dict]:
    """Each completion check takes the next verdict (the last one repeats); returns the metas seen."""
    seen: list[dict] = []

    def judge(meta):
        seen.append(meta)
        data = verdicts[min(len(seen) - 1, len(verdicts) - 1)]
        return "Check.\n\n```json\n" + json.dumps(data) + "\n```\n"

    monkeypatch.setattr(mock, "_judge", judge)
    return seen


async def set_limits(h: Harness, pid: str, **limits) -> None:
    r = await h.client.patch(f"/api/projects/{pid}", json={"limits": limits})
    assert r.status_code == 200, r.text


async def run_goal(h: Harness, pid: str, done_when: str = "") -> str:
    """Start the demo goal and approve every gate except the final decision."""
    r = await h.post(
        f"/api/projects/{pid}/messages", {"content": DEMO_GOAL, "mode": "goal", "done_when": done_when}, 201
    )
    await h.idle()
    for _ in range(20):
        gates = [a for a in await pending(h, pid) if a["kind"] != "decision"]
        if not gates:
            break
        for g in gates:
            await h.post(f"/api/projects/{pid}/approvals/{g['id']}/decision", {"decision": "approve"}, 200)
        await h.idle()
    return r.json()["workflow"]["id"]


def texts(h: Harness, wid: str) -> list[str]:
    with h.ctx.tx() as s:
        return [m.content for m in s.scalars(select(Message).where(Message.workflow_id == wid))]


async def test_autopilot_is_off_by_default(h: Harness, monkeypatch):
    seen = scripted_judge(monkeypatch, [{"done": False, "gaps": ["x"]}])
    pid = await h.project_id()
    wid = await run_goal(h, pid)
    wf, _ = state(h, wid)
    assert wf.phase == "awaiting_decision" and wf.revision == 0 and wf.autopilot_round == 0
    assert seen == []


async def test_a_failed_check_replans_by_itself_until_done(h: Harness, monkeypatch):
    seen = scripted_judge(
        monkeypatch,
        [
            {"done": False, "gaps": ["No ablation without the projection layer was run"], "progress": True},
            {"done": True, "gaps": [], "progress": True},
        ],
    )
    calls = record_prompts(h)
    pid = await h.project_id()
    await set_limits(h, pid, autopilot_rounds=3)
    wid = await run_goal(h, pid, done_when="An ablation without the projection layer is reported.")
    wf, _ = state(h, wid)
    assert wf.status == "waiting_approval" and wf.phase == "awaiting_decision"
    assert wf.revision == 1 and wf.autopilot_round == 1 and len(seen) == 2
    assert wf.done_when == "An ablation without the projection layer is reported."
    # The re-plan saw the gap as the completion check's request, and the criteria.
    plans = [c for c in calls if c["purpose"] == "plan"]
    assert len(plans) == 2
    assert "The completion check requested changes" in plans[1]["prompt"]
    assert "No ablation without the projection layer was run" in plans[1]["prompt"]
    assert "Done when" in plans[0]["prompt"]
    judges = [c for c in calls if c["purpose"] == "judge"]
    assert "An ablation without the projection layer is reported." in judges[0]["prompt"]
    assert "Gaps found by the previous completion check" in judges[1]["prompt"]
    synth = [c for c in calls if c["purpose"] == "synthesize"]
    assert len(synth) == 1 and "completion criteria met" in synth[0]["prompt"]
    # Tasks of both revisions exist; the human decides once, at the end.
    with h.ctx.tx() as s:
        revs = {t.revision for t in s.scalars(select(Task).where(Task.workflow_id == wid))}
    assert revs == {0, 1}
    assert len([a for a in await pending(h, pid) if a["kind"] == "decision"]) == 1
    assert any("Autopilot: not done yet" in t for t in texts(h, wid))
    assert any("completion check passed" in t for t in texts(h, wid))


async def test_autopilot_stops_when_a_round_makes_no_progress(h: Harness, monkeypatch):
    scripted_judge(monkeypatch, [{"done": False, "gaps": ["Run the ablation"], "progress": True}])
    pid = await h.project_id()
    await set_limits(h, pid, autopilot_rounds=5)
    wid = await run_goal(h, pid)
    wf, _ = state(h, wid)
    # The same gap twice: one re-plan, then the human.
    assert wf.phase == "awaiting_decision" and wf.autopilot_round == 1 and wf.revision == 1
    assert any("closed none of the gaps" in t for t in texts(h, wid))


async def test_the_judge_saying_no_progress_also_stops(h: Harness, monkeypatch):
    scripted_judge(
        monkeypatch,
        [
            {"done": False, "gaps": ["gap A"], "progress": True},
            {"done": False, "gaps": ["gap A, reworded"], "progress": False},
        ],
    )
    pid = await h.project_id()
    await set_limits(h, pid, autopilot_rounds=5)
    wid = await run_goal(h, pid)
    wf, _ = state(h, wid)
    assert wf.autopilot_round == 1 and wf.phase == "awaiting_decision"


async def test_autopilot_stops_at_its_limit(h: Harness, monkeypatch):
    n = iter(range(100))

    def judge(meta):
        return "```json\n" + json.dumps({"done": False, "gaps": [f"gap {next(n)}"], "progress": True}) + "\n```\n"

    monkeypatch.setattr(mock, "_judge", judge)
    calls = record_prompts(h)
    pid = await h.project_id()
    await set_limits(h, pid, autopilot_rounds=2, max_revisions=1)
    wid = await run_goal(h, pid)
    wf, _ = state(h, wid)
    # Autopilot re-plans do not use up the human's max_revisions.
    assert wf.status == "waiting_approval" and wf.autopilot_round == 2 and wf.revision == 2
    assert any("limit of 2 round(s) is reached" in t for t in texts(h, wid))
    synth = [c for c in calls if c["purpose"] == "synthesize"]
    assert "still finds these gaps" in synth[0]["prompt"] and "gap 2" in synth[0]["prompt"]


async def test_completion_criteria_belong_to_a_goal(h: Harness):
    pid = await h.project_id()
    r = await h.post(f"/api/projects/{pid}/messages", {"content": "hi", "mode": "chat", "done_when": "x"})
    assert r.status_code == 400, r.text


async def test_requested_changes_restart_rework_rounds(h: Harness, monkeypatch):
    """A new revision reviews all its tasks, even when the previous one used automatic rework rounds."""
    seen = scripted_reviews(
        monkeypatch,
        [{"verdict": "revise", "issues": ["T1: fix"], "revise": ["T1"]}, {"verdict": "accept", "issues": []}],
    )
    pid = await h.project_id()
    wid = await run_goal(h, pid)
    wf, _ = state(h, wid)
    assert wf.review_round == 1
    [d] = [a for a in await pending(h, pid) if a["kind"] == "decision"]
    before = len(seen)
    await decide(h, pid, d["id"], "request_changes", "Go deeper")
    for _ in range(20):
        gates = [a for a in await pending(h, pid) if a["kind"] != "decision"]
        if not gates:
            break
        for g in gates:
            await h.post(f"/api/projects/{pid}/approvals/{g['id']}/decision", {"decision": "approve"}, 200)
        await h.idle()
    wf, tasks = state(h, wid)
    assert wf.revision == 1 and wf.review_round == 0
    reviewed = {title for meta in seen[before:] for title in meta["task_titles"]}
    with h.ctx.tx() as s:
        current = {t.title for t in s.scalars(select(Task).where(Task.workflow_id == wid, Task.revision == 1))}
    assert reviewed == current


def test_the_judge_is_the_most_independent_agent():
    manager = Agent(id="m", role="manager", cli="claude_code", position=0)
    a = Agent(id="a", role="researcher", cli="claude_code", position=1)
    b = Agent(id="b", role="reviewer", cli="codex_cli", position=2)
    c = Agent(id="c", role="researcher", cli="codex_cli", position=3)
    tasks = [Task(key="T1", assignee_id="a"), Task(key="T2", assignee_id="c")]
    # Claude Code and Codex wrote one task each; b is not an author and is a reviewer.
    assert judge_for(tasks, [manager, a, b, c], manager).id == "b"
    tasks = [Task(key="T1", assignee_id="a"), Task(key="T2", assignee_id="m")]
    assert judge_for(tasks, [manager, a, b, c], manager).id == "b"  # another vendor first
    assert judge_for(tasks, [], manager).id == "m"
