"""Exporting a workflow as one Markdown file."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import Harness, pending, start_goal
from test_coding import codex, coding_plan, coding_project, fake_bin, gateway_env, repo_dir, scripted_plan  # noqa: F401
from test_experiments import experiment_project, fake_jobs, plan, run_then_answer
from test_experiments import repo_dir as exp_repo_dir  # noqa: F401
from test_permissions import scripted

from app.services.export import _fence


async def test_a_simulated_workflow_exports_every_part(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    while aps := await pending(h, pid):  # a gated file write, then the decision
        await h.post(
            f"/api/projects/{pid}/approvals/{aps[0]['id']}/decision", {"decision": "approve", "note": "go"}, 200
        )
        await h.idle()
    assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "completed"
    r = await h.client.get(f"/api/projects/{pid}/workflows/{wid}/export")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert f'filename="researchos-{wid}-r0.md"' in r.headers["content-disposition"]
    text = r.text
    assert text.startswith(f"# Workflow {wid}: ")
    assert "**Simulated.** Every model call in this workflow was answered by the Mock provider" in text
    for heading in (
        "## Overview",
        "## Plan",
        "## Tasks",
        "### T1:",
        "## Peer review",
        "## Decision",
        "## Report",
        "## Model calls",
        "## Timeline",
    ):
        assert heading in text, heading
    assert "**Human decision: approved**" in text and 'Note: "go"' in text
    assert str(h.data_dir) not in text and str(Path.home()) not in text  # shareable


async def test_runs_code_and_diffs_are_exported_with_paths_hidden(tmp_path, repo_dir, codex, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x\n"}))
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo_dir, ["src/**"])
        scripted_plan(h, coding_plan())
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wid = r.json()["workflow"]["id"]
        text = (await h.client.get(f"/api/projects/{pid}/workflows/{wid}/export")).text
        assert "#### Code (observed by ResearchOS)" in text and "`src/pkg/model.py`" in text
        assert "## Appendix: code diffs" in text and "+    return x" in text
        assert str(h.data_dir) not in text


async def test_experiment_runs_are_listed_with_their_outputs(tmp_path, exp_repo_dir, monkeypatch):  # noqa: F811
    fake_jobs(monkeypatch)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, exp_repo_dir)
        scripted(h, plan(), run_then_answer(seeds=(5,)))
        wid = await start_goal(h, pid)
        await h.idle()
        [job] = await h.get(f"/api/projects/{pid}/jobs")
        text = (await h.client.get(f"/api/projects/{pid}/workflows/{wid}/export")).text
        assert "#### Experiment runs (observed by ResearchOS)" in text
        assert f"**{job['id']}** `exp` on HEAD: succeeded, exit code 0" in text
        assert "Output files: `metrics.json`" in text and "training with seed 5" in text
        assert f"<data>/jobs/{pid}/{wid}/{job['id']}" in text  # the data folder is hidden


async def test_save_to_the_workspace_and_ownership(h: Harness):
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    for _ in range(2):  # saving again replaces the earlier export
        r = await h.post(f"/api/projects/{pid}/workflows/{wid}/export/save", {}, 201)
        assert r.json()["path"] == f"exports/researchos-{wid}-r0.md"
    text, _ = h.ctx.workspace(pid).read_text(r.json()["path"])
    assert text.startswith(f"# Workflow {wid}")
    other = (await h.post("/api/projects", {"name": "Other", "description": "", "context": ""}, 201)).json()["id"]
    assert (await h.client.get(f"/api/projects/{other}/workflows/{wid}/export")).status_code == 404


def test_agent_text_cannot_break_out_of_a_code_block():
    fenced = _fence("before\n```\n# injected heading\n````\nafter")
    assert fenced.startswith("`````\n") and fenced.endswith("\n`````")
