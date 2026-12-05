"""What reviewers and the manager see of the platform's own records, and reviewer reads (found in the
first full real run on a thesis repository, 2026-12-05: a reviewer said tests were not run although
ResearchOS had run them, and could not check code outside the diff)."""

from __future__ import annotations

import json

from conftest import Harness, start_goal
from test_coding import codex, coding_plan, coding_project, fake_bin, gateway_env, git, repo_dir  # noqa: F401
from test_experiments import experiment_project, fake_jobs, plan, run_then_answer
from test_experiments import repo_dir as exp_repo_dir  # noqa: F401
from test_permissions import scripted

from app.services import jobs


def capture(h: Harness, script=None):
    """Record every prompt by purpose; `script(purpose, prompt, n)` may replace a reply."""
    from app.models import Message

    original = h.ctx.engine._call
    seen: dict[str, list[str]] = {}

    async def fake(**kw):
        seen.setdefault(kw["purpose"], []).append(kw["prompt"])
        result = script(kw["purpose"], kw["prompt"], len(seen[kw["purpose"]])) if script else None
        if result is None:
            return await original(**kw)
        with h.ctx.tx() as s:
            m = Message(
                project_id=kw["project_id"],
                workflow_id=kw["workflow_id"],
                author_type="agent",
                agent_id=kw["agent_id"],
                kind=kw["kind"],
                content="ok",
            )
            s.add(m)
            s.flush()
            return "ok", result, m.id

    h.ctx.engine._call = fake  # type: ignore[method-assign]
    return seen


async def test_reviews_and_the_proposal_see_runs_the_platform_observed(tmp_path, exp_repo_dir, monkeypatch):  # noqa: F811
    from sqlalchemy import select

    from app.models import Job

    fake_jobs(monkeypatch)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, exp_repo_dir)
        scripted(h, plan(), run_then_answer(seeds=(2,)))
        seen = capture(h)
        wid = await start_goal(h, pid)
        await h.idle()
        with h.ctx.tx() as s:
            job_id = s.scalars(select(Job).where(Job.workflow_id == wid)).one().id
        for purpose in ("review", "synthesize"):
            text = seen[purpose][0]
            assert "Observed by ResearchOS (platform records, not agent claims" in text
            assert f"run {job_id} `exp` (script=scripts/exp.py, seed=2) on HEAD: succeeded, exit code 0" in text
        assert "check it against the platform records" in seen["synthesize"][0]


async def test_a_reviewer_reads_the_coding_branch_and_sees_the_observed_tests(tmp_path, repo_dir, codex, monkeypatch):  # noqa: F811
    from test_coding import scripted_plan

    from app.orchestration.prompts import ReadRequest, Review

    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x  # FIXED\n"}))
    monkeypatch.setattr(jobs, "available", lambda: (True, ""))
    monkeypatch.setattr(
        jobs,
        "run",
        lambda spec, cancel=None: jobs.JobResult("succeeded", 0, 1.0, 5.0, "....\n92 passed in 4.12s\n", ""),
    )
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo_dir, ["src/**"])
        r = await h.client.patch(f"/api/projects/{pid}", json={"repo_test_commands": {"unit": "{python} -m pytest -q"}})
        assert r.status_code == 200
        p = coding_plan()
        from app.orchestration.prompts import PermissionRequest

        p.tasks[0].permissions.append(PermissionRequest(capability="tests.run", scope=["unit"], reason="check"))
        scripted_plan(h, p)

        def script(purpose, prompt, n):
            if purpose != "review":
                return None
            if n == 1:
                assert "request up to 3 round(s) of 'reads'" in prompt and '"task": "<key>"' in prompt
                assert "tests `unit` run by ResearchOS on that branch: succeeded (exit code 0), 92 passed" in prompt
                return Review(
                    reads=[
                        ReadRequest(tool="repo.read_file", args={"path": "src/pkg/model.py", "task": "T1"}),
                        ReadRequest(tool="repo.read_file", args={"path": "src/pkg/model.py"}),
                        ReadRequest(tool="repo.read_file", args={"path": ".env", "task": "T1"}),
                        ReadRequest(tool="repo.read_file", args={"path": "x.py", "task": "T9"}),
                    ]
                )
            assert "return x  # FIXED" in prompt  # the branch
            assert "return -x  # SIGN CHECK" in prompt  # the repository's HEAD
            assert "[refused:" in prompt and "No branch to read for task 'T9'" in prompt
            assert "TOKEN=abc" not in prompt  # secrets stay hidden on a branch too
            assert "more read round(s)" in prompt
            return Review(verdict="accept")

        seen = capture(h, script)
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wf = await h.get(f"/api/projects/{pid}/workflows/{r.json()['workflow']['id']}")
        assert wf["status"] == "waiting_approval", wf
        assert len(seen["review"]) == 2


async def test_review_reads_stop_after_the_last_round(tmp_path, repo_dir, codex, monkeypatch):  # noqa: F811
    from test_coding import scripted_plan

    from app.orchestration.prompts import ReadRequest, Review

    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x\n"}))
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo_dir, ["src/**"])
        scripted_plan(h, coding_plan())

        def script(purpose, prompt, n):
            if purpose == "review":  # always asks to read more
                return Review(reads=[ReadRequest(tool="repo.read_file", args={"path": "README.md"})])
            return None

        seen = capture(h, script)
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix it.", "mode": "goal"}, 201)
        await h.idle()
        assert len(seen["review"]) == 4  # the first call and three read rounds, then the review stands
        assert "No read rounds left" in seen["review"][-1]
        wf = await h.get(f"/api/projects/{pid}/workflows/{r.json()['workflow']['id']}")
        assert wf["phase"] == "awaiting_decision", wf


async def test_a_dependent_task_sees_what_was_observed_for_its_dependencies(tmp_path, exp_repo_dir, monkeypatch):  # noqa: F811
    from app.orchestration.prompts import ExperimentRequest, PermissionRequest, Plan, PlannedTask, TaskResult

    fake_jobs(monkeypatch)
    p = Plan(
        tasks=[
            PlannedTask(
                key="T1",
                title="Run",
                assignee="researcher",
                permissions=[PermissionRequest(capability="experiment.run", scope=["exp"])],
            ),
            PlannedTask(key="T2", title="Write up", assignee="engineer", depends_on=["T1"]),
        ]
    )
    prompts_seen = []

    def task_script(prompt, n):
        prompts_seen.append(prompt)
        if "Your task (T1)" in prompt and n == 1:
            return TaskResult(
                experiments=[ExperimentRequest(command="exp", args={"script": "scripts/exp.py", "seed": 1})]
            )
        return TaskResult(summary="done")

    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, exp_repo_dir)
        scripted(h, p, task_script)
        await start_goal(h, pid)
        await h.idle()
        t2 = next(x for x in prompts_seen if "Your task (T2)" in x)
        assert "Observed by ResearchOS" in t2 and "`exp` (script=scripts/exp.py, seed=1) on HEAD: succeeded" in t2
