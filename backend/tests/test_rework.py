"""Automatic rework: a "revise" review sends the tasks back to their authors without the human."""

from __future__ import annotations

import json

import pytest
from conftest import Harness, pending, start_goal
from sqlalchemy import select

from app.models import Message, Task, Workflow
from app.providers import mock


def scripted_reviews(monkeypatch: pytest.MonkeyPatch, verdicts: list[dict]) -> list[dict]:
    """Each review call takes the next verdict (the last one repeats); returns the review metas seen."""
    seen: list[dict] = []

    def review(meta):
        seen.append(meta)
        data = verdicts[min(len(seen) - 1, len(verdicts) - 1)]
        return "Review.\n\n```json\n" + json.dumps(data) + "\n```\n"

    monkeypatch.setattr(mock, "_review", review)
    return seen


def record_prompts(h: Harness) -> list[dict]:
    calls: list[dict] = []
    original = h.ctx.engine._call

    async def spy(**kw):
        calls.append(kw)
        return await original(**kw)

    h.ctx.engine._call = spy  # type: ignore[method-assign]
    return calls


async def run_to_decision(h: Harness, pid: str) -> str:
    """Start the demo goal and approve every gate except the final decision."""
    wid = await start_goal(h, pid)
    for _ in range(10):
        gates = [a for a in await pending(h, pid) if a["kind"] != "decision"]
        if not gates:
            break
        for g in gates:
            await h.post(f"/api/projects/{pid}/approvals/{g['id']}/decision", {"decision": "approve"}, 200)
        await h.idle()
    return wid


def state(h: Harness, wid: str) -> tuple[Workflow, dict[str, Task]]:
    with h.ctx.tx() as s:
        wf = s.get(Workflow, wid)
        tasks = {t.key: t for t in s.scalars(select(Task).where(Task.workflow_id == wid))}
        s.expunge_all()
    return wf, tasks


async def test_a_revise_verdict_reworks_the_task_then_goes_to_the_human(h: Harness, monkeypatch):
    seen = scripted_reviews(
        monkeypatch,
        [
            {"verdict": "revise", "issues": ["T1: the search queries were never run"], "revise": ["T1"]},
            {"verdict": "accept", "issues": []},
        ],
    )
    calls = record_prompts(h)
    pid = await h.project_id()
    wid = await run_to_decision(h, pid)
    wf, tasks = state(h, wid)
    assert wf.status == "waiting_approval" and wf.phase == "awaiting_decision" and wf.review_round == 1
    assert tasks["T1"].attempts == 2 and all(t.attempts == 1 for k, t in tasks.items() if k != "T1")
    assert tasks["T1"].status == "completed" and tasks["T1"].feedback is None
    assert "previous_output" not in tasks["T1"].input
    # The redo saw its previous attempt and the reviewer's point; the human was not asked in between.
    redo = [c for c in calls if c["purpose"] == "execute_task" and c.get("task_id") == tasks["T1"].id][-1]
    assert "Your previous attempt:" in redo["prompt"] and "the search queries were never run" in redo["prompt"]
    assert "A teammate's review asked for changes" in redo["prompt"]
    # Round 1 re-reviews only the redone task.
    assert seen[-1]["task_titles"] == [tasks["T1"].title]
    [decision] = [a for a in await pending(h, pid) if a["kind"] == "decision"]
    assert decision
    synth = [c for c in calls if c["purpose"] == "synthesize"][-1]
    assert "after rework round 1" in synth["prompt"] and "automatic rework round(s)" in synth["prompt"]
    with h.ctx.tx() as s:
        kinds = [m.content for m in s.scalars(select(Message).where(Message.workflow_id == wid))]
    assert any("redo them now (automatic round 1 of 2)" in c for c in kinds)


async def test_rework_stops_at_the_limit_and_the_open_issues_go_to_the_human(h: Harness, monkeypatch):
    scripted_reviews(monkeypatch, [{"verdict": "revise", "issues": ["still wrong"], "revise": []}])
    pid = await h.project_id()
    wid = await run_to_decision(h, pid)
    wf, tasks = state(h, wid)
    assert wf.status == "waiting_approval" and wf.review_round == 2
    assert max(t.attempts for t in tasks.values()) == 3  # the first try and two automatic rounds
    with h.ctx.tx() as s:
        texts = [m.content for m in s.scalars(select(Message).where(Message.workflow_id == wid))]
    assert any("limit of 2 automatic rework round(s) is reached" in t for t in texts)


async def test_rework_can_be_switched_off(h: Harness, monkeypatch):
    scripted_reviews(monkeypatch, [{"verdict": "revise", "issues": ["x"], "revise": ["T1"]}])
    pid = await h.project_id()
    r = await h.client.patch(f"/api/projects/{pid}", json={"limits": {"max_review_rounds": 0}})
    assert r.status_code == 200, r.text
    wid = await run_to_decision(h, pid)
    wf, tasks = state(h, wid)
    assert wf.status == "waiting_approval" and wf.review_round == 0
    assert all(t.attempts == 1 for t in tasks.values())


async def test_an_accept_goes_straight_to_the_human(h: Harness):
    pid = await h.project_id()
    wid = await run_to_decision(h, pid)
    wf, tasks = state(h, wid)
    assert wf.status == "waiting_approval" and wf.review_round == 0
    assert all(t.attempts == 1 for t in tasks.values())
