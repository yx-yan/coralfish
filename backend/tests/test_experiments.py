"""Experiments as background jobs (ADR 0008, step 4, second part).

Workflow tests replace `jobs.run` with a stand-in that writes an output file, so they run on any
system; one test runs a real sandboxed job on macOS.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Harness, pending, start_goal
from test_jobs import macos
from test_permissions import scripted
from test_repo import make_repo

from app.services import commands, jobs

PY = sys.executable


@pytest.fixture
def repo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("repos")
    root = make_repo(base / "thesis", base / "outside")
    (root / "scripts").mkdir()
    (root / "scripts" / "exp.py").write_text(
        "import json, sys\nseed, out = int(sys.argv[1]), sys.argv[2]\n"
        "print('training with seed', seed)\n"
        "json.dump({'seed': seed, 'reward': 1.5 * seed}, open(out + '/metrics.json', 'w'))\n"
    )
    (root / "configs").mkdir()
    (root / "configs" / "ppo.yaml").write_text("lr: 0.001\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(base), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
    subprocess.run(["git", "add", "scripts", "configs"], cwd=root, check=True, env=env)
    subprocess.run(["git", "commit", "-qm", "scripts"], cwd=root, check=True, env=env)
    return root


# ---- command templates ----------------------------------------------------------------------------
def test_templates_take_only_typed_values(tmp_path: Path):
    argv = commands.parse(
        "{python} -m train --config {config:path:configs/} --seed={seed:int} --lr {lr:float} "
        "--algo {algo:choice:ppo|sac} --tag {tag:word} --out {out}"
    )
    assert commands.params(argv) == {
        "config": "path:configs/",
        "seed": "int",
        "lr": "float",
        "algo": "choice:ppo|sac",
        "tag": "word",
    }
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "a.yaml").write_text("x: 1\n")
    good = {"config": "configs/a.yaml", "seed": 7, "lr": "3e-4", "algo": "sac", "tag": "run-1"}
    out = commands.resolve(argv, good, "/env/bin/python", tmp_path / "out", tmp_path)
    assert out == [
        "/env/bin/python",
        "-m",
        "train",
        "--config",
        "configs/a.yaml",
        "--seed=7",
        "--lr",
        "3e-4",
        "--algo",
        "sac",
        "--tag",
        "run-1",
        "--out",
        str(tmp_path / "out"),
    ]
    for bad in (
        {**good, "seed": "7; rm -rf /"},
        {**good, "seed": -1},
        {**good, "lr": "1e-4 --evil"},
        {**good, "algo": "dqn"},
        {**good, "tag": "--flag"},
        {**good, "tag": ".."},
        {**good, "config": "configs/../../etc/passwd"},
        {**good, "config": "/etc/passwd"},
        {**good, "config": "configs/missing.yaml"},
        {**good, "extra": 1},
        {k: v for k, v in good.items() if k != "seed"},
    ):
        with pytest.raises(commands.CommandError):
            commands.resolve(argv, bad, "/env/bin/python", tmp_path / "out", tmp_path)
    (tmp_path / "configs" / "link.yaml").symlink_to("/etc/hosts")
    with pytest.raises(commands.CommandError, match="symbolic link"):
        commands.resolve(argv, {**good, "config": "configs/link.yaml"}, "/p", tmp_path / "out", tmp_path)


def test_environment_assignments_are_human_set_and_may_use_only_out(tmp_path: Path):
    argv = commands.parse("SG_RUNS_ROOT={out} MODE=fast {python} -m train --seed {seed:int}")
    assert commands.params(argv) == {"seed": "int"}
    out = commands.resolve(argv, {"seed": 1}, "/env/python", tmp_path / "o", tmp_path)
    env, cmd = commands.split_env(out)
    assert env == {"SG_RUNS_ROOT": str(tmp_path / "o"), "MODE": "fast"}
    assert cmd == ["/env/python", "-m", "train", "--seed", "1"]
    for bad in (
        "PATH=/tmp {python} x",  # set by ResearchOS
        "DYLD_INSERT_LIBRARIES=/x.dylib {python} x",
        "PYTHONPATH={out} {python} x",
        "SEED={seed:int} {python} x",  # agents never set the environment
        "ONLY=env",
    ):
        with pytest.raises(commands.CommandError):
            commands.parse(bad)


def test_template_validation():
    for bad in (
        "python train.py",  # not {python} and not absolute
        "{python} train.py {seed}",  # no type
        "{python} {seed:int} {seed:int}",
        "{python} --x {x:regex:.*}",
        "{python} --cfg {c:path:/etc/}",
        "{python} --cfg {c:path:../}",
        "/bin/echo {python}",
        "{python} --x {{y}}",
    ):
        with pytest.raises(commands.CommandError):
            commands.parse(bad)


def test_experiment_limits():
    assert jobs.experiment_limits({"wall_min": 30}) == {"wall_min": 30, "mem_gb": 8}
    for bad in ({"wall_min": 0}, {"mem_gb": 1000}, {"cpu": 3}, {"wall_min": "60"}):
        with pytest.raises(jobs.JobError):
            jobs.experiment_limits(bad)


# ---- workflows ------------------------------------------------------------------------------------
def fake_jobs(monkeypatch, status: str = "succeeded"):
    """jobs.run without the sandbox: write the output the real script would write."""
    calls = []

    def run(spec, cancel=None):
        calls.append(spec)
        spec.out_dir.mkdir(parents=True, exist_ok=True)
        seed = int(spec.argv[spec.argv.index("scripts/exp.py") + 1])
        (spec.out_dir / "metrics.json").write_text(json.dumps({"seed": seed, "reward": 1.5 * seed}))
        (spec.out_dir / "output.log").write_text(f"training with seed {seed}\n")
        return jobs.JobResult(
            status,
            0 if status == "succeeded" else 1,
            2.0,
            50.0,
            f"training with seed {seed}\n",
            str(spec.out_dir / "output.log"),
        )

    monkeypatch.setattr(jobs, "available", lambda: (True, ""))
    monkeypatch.setattr(jobs, "run", run)
    return calls


async def experiment_project(h: Harness, repo: Path, level: str = "delegate") -> str:
    pid = await h.project_id()
    r = await h.client.patch(
        f"/api/projects/{pid}",
        json={
            "repo_path": str(repo),
            "repo_python": PY,
            "repo_experiment_commands": {"exp": "{python} {script:path:scripts/} {seed:int} {out}"},
            "repo_experiment_limits": {"wall_min": 5, "mem_gb": 2},
            "permissions": {"experiment.run": {"level": level, "scope": ["*"]}},
        },
    )
    assert r.status_code == 200, r.text
    return pid


def plan():
    from app.orchestration.prompts import PermissionRequest, Plan, PlannedTask

    return Plan(
        tasks=[
            PlannedTask(
                key="T1",
                title="Run the baseline",
                assignee="researcher",
                permissions=[PermissionRequest(capability="experiment.run", scope=["exp"], reason="numbers")],
            )
        ]
    )


def run_then_answer(seeds=(3,)):
    from app.orchestration.prompts import ExperimentRequest, TaskResult

    def script(prompt: str, n: int):
        if n == 1:
            assert "Experiment commands you may run" in prompt and "exp:" in prompt
            return TaskResult(
                experiments=[
                    ExperimentRequest(command="exp", args={"script": "scripts/exp.py", "seed": s}, reason="baseline")
                    for s in seeds
                ]
            )
        return TaskResult(summary="reward reported")

    return script


async def test_delegated_runs_queue_run_and_continue_the_task(tmp_path, repo_dir, monkeypatch):
    from sqlalchemy import select

    from app.models import Job, Task

    calls = fake_jobs(monkeypatch)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir)
        seen = scripted(h, plan(), run_then_answer(seeds=(3, 4)))
        wid = await start_goal(h, pid)
        await h.idle()
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf  # the proposal: the task finished after its runs
        assert [c.argv[1:3] for c in calls] == [["scripts/exp.py", "3"], ["scripts/exp.py", "4"]]
        spec = calls[0]
        assert spec.argv[0] == PY and spec.argv[3] == str(spec.out_dir)
        assert spec.out_dir.is_relative_to(h.ctx.settings.data_dir / "jobs" / pid / wid)
        assert spec.cwd.is_relative_to(h.ctx.settings.data_dir / "worktrees")  # detached at HEAD
        assert spec.limits.wall_s == 300 and spec.limits.mem_mb == 2048
        assert (spec.cwd / "scripts" / "exp.py").exists()
        with h.ctx.tx() as s:
            js = list(s.scalars(select(Job).where(Job.workflow_id == wid)))
            t1 = s.scalars(select(Task).where(Task.workflow_id == wid)).one()
            assert {j.status for j in js} == {"succeeded"} and t1.status == "completed"
            ids = [j.id for j in js]
        [first, second] = seen[t1.id]
        assert "Results of your runs (observed by the platform)" in second
        assert all(i in second for i in ids) and '"reward": 4.5' in second and "metrics.json" in second
        assert "Cite the job id" in second
        listed = await h.get(f"/api/projects/{pid}/jobs?workflow_id={wid}")
        assert {j["status"] for j in listed} == {"succeeded"} and listed[0]["argv"][0] == PY


async def test_at_ask_each_run_waits_for_the_human(tmp_path, repo_dir, monkeypatch):
    from sqlalchemy import select

    from app.models import Job, Task

    calls = fake_jobs(monkeypatch)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir, level="ask")
        scripted(h, plan(), run_then_answer())
        wid = await start_goal(h, pid)
        await h.idle()
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_job" and calls == []
        grants = [a for a in await pending(h, pid) if a["kind"] == "grant"]
        assert grants == []  # the plan did not ask: the run does
        [ap] = [a for a in await pending(h, pid) if a["kind"] == "job"]
        assert "scripts/exp.py 3" in ap["proposed_action"] and PY in ap["proposed_action"]
        with h.ctx.tx() as s:
            [job] = s.scalars(select(Job).where(Job.workflow_id == wid)).all()
            assert job.status == "awaiting_approval"
        await h.post(f"/api/projects/{pid}/approvals/{ap['id']}/decision", {"decision": "approve"}, 200)
        await h.idle()
        assert len(calls) == 1
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf
        with h.ctx.tx() as s:
            assert s.scalars(select(Task).where(Task.workflow_id == wid)).one().status == "completed"


async def test_rejected_runs_let_the_task_continue_with_the_note(tmp_path, repo_dir, monkeypatch):
    calls = fake_jobs(monkeypatch)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir, level="ask")
        seen = scripted(h, plan(), run_then_answer())
        wid = await start_goal(h, pid)
        await h.idle()
        [ap] = [a for a in await pending(h, pid) if a["kind"] == "job"]
        await h.post(
            f"/api/projects/{pid}/approvals/{ap['id']}/decision", {"decision": "reject", "note": "use seed 5"}, 200
        )
        await h.idle()
        assert calls == []
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf
        second = next(iter(seen.values()))[1]
        assert "Status: rejected" in second and "use seed 5" in second


async def test_bad_arguments_are_refused_without_a_job(tmp_path, repo_dir, monkeypatch):
    from app.orchestration.prompts import ExperimentRequest, TaskResult

    calls = fake_jobs(monkeypatch)

    def script(prompt: str, n: int):
        if n == 1:
            return TaskResult(
                experiments=[
                    ExperimentRequest(command="exp", args={"script": "../outside/private.txt", "seed": 1}),
                    ExperimentRequest(command="rm", args={}),
                ]
            )
        assert "must be a file path under scripts/" in prompt and "Not an experiment this task may run" in prompt
        return TaskResult(summary="gave up")

    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir)
        scripted(h, plan(), script)
        wid = await start_goal(h, pid)
        await h.idle()
        assert calls == []
        assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"
        assert await h.get(f"/api/projects/{pid}/jobs") == []


async def test_without_a_grant_the_prompt_offers_no_experiments(tmp_path, repo_dir, monkeypatch):
    from app.orchestration.prompts import Plan, PlannedTask, TaskResult

    fake_jobs(monkeypatch)
    prompts_seen = []

    def script(prompt, n):
        prompts_seen.append(prompt)
        return TaskResult(summary="no runs")

    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir)
        scripted(h, Plan(tasks=[PlannedTask(key="T1", title="Think", assignee="researcher")]), script)
        await start_goal(h, pid)
        await h.idle()
        assert prompts_seen and "Experiment commands you may run" not in prompts_seen[0]


async def test_a_job_running_at_restart_is_interrupted_not_rerun(tmp_path, repo_dir, monkeypatch):
    from sqlalchemy import select

    from app.models import Job

    calls = fake_jobs(monkeypatch)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir)
        seen = scripted(h, plan(), run_then_answer())
        engine = h.ctx.engine
        kick = engine._kick_jobs
        engine._kick_jobs = lambda: None  # type: ignore[method-assign]  # the server "stops" before the worker
        wid = await start_goal(h, pid)
        await h.idle()
        assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_job"
        with h.ctx.tx() as s:
            job = s.scalars(select(Job).where(Job.workflow_id == wid)).one()
            job.status = "running"  # as if the server died mid-run
        engine._kick_jobs = kick  # type: ignore[method-assign]
        await engine.recover()
        await h.idle()
        assert calls == []  # never restarted
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf
        second = next(iter(seen.values()))[1]
        assert "Status: interrupted" in second and "was not restarted" in second


async def test_cancelling_a_queued_job_and_a_workflow(tmp_path, repo_dir, monkeypatch):
    from sqlalchemy import select

    from app.models import Job

    calls = fake_jobs(monkeypatch)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir)
        scripted(h, plan(), run_then_answer(seeds=(1, 2)))
        h.ctx.engine._kick_jobs = lambda: None  # type: ignore[method-assign]
        wid = await start_goal(h, pid)
        await h.idle()
        jobs_ = await h.get(f"/api/projects/{pid}/jobs")
        assert {j["status"] for j in jobs_} == {"queued"}
        r = await h.post(f"/api/projects/{pid}/jobs/{jobs_[0]['id']}/cancel", {}, 200)
        assert r.json()["status"] == "cancelled"
        await h.post(f"/api/projects/{pid}/jobs/{jobs_[0]['id']}/cancel", {}, 409)
        assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_job"  # one left
        await h.post(f"/api/projects/{pid}/workflows/{wid}/cancel", {}, 200)
        await h.idle()
        with h.ctx.tx() as s:
            assert {j.status for j in s.scalars(select(Job).where(Job.workflow_id == wid))} == {"cancelled"}
        assert calls == []


@macos
async def test_a_real_sandboxed_experiment(tmp_path, repo_dir):
    from sqlalchemy import select

    from app.models import Job

    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir)
        seen = scripted(h, plan(), run_then_answer(seeds=(6,)))
        wid = await start_goal(h, pid)
        await h.ctx.engine.idle(timeout=60)
        with h.ctx.tx() as s:
            job = s.scalars(select(Job).where(Job.workflow_id == wid)).one()
            assert job.status == "succeeded", (job.status, job.log_tail, job.error)
            assert "training with seed 6" in job.log_tail
            assert json.loads((Path(job.out_dir) / "metrics.json").read_text()) == {"seed": 6, "reward": 9.0}
            assert (
                subprocess.run(["git", "status", "--porcelain"], cwd=job.cwd, capture_output=True, text=True).stdout
                == ""
            )  # the job could not write the worktree
        assert '"reward": 9.0' in next(iter(seen.values()))[1]


async def test_cancelling_a_running_job_stops_it_and_the_task_continues(tmp_path, repo_dir, monkeypatch):
    import asyncio

    started = []

    def run(spec, cancel=None):
        started.append(spec)
        assert cancel is not None and cancel.wait(10)  # the worker thread waits like a real job
        return jobs.JobResult("cancelled", -9, 0.5, 10.0, "[ResearchOS: cancelled by the human]", "")

    monkeypatch.setattr(jobs, "available", lambda: (True, ""))
    monkeypatch.setattr(jobs, "run", run)
    async with Harness(tmp_path / "data") as h:
        pid = await experiment_project(h, repo_dir)
        seen = scripted(h, plan(), run_then_answer())
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Run it.", "mode": "goal"}, 201)
        wid = r.json()["workflow"]["id"]  # not start_goal: it waits until the engine is idle
        for _ in range(250):
            await asyncio.sleep(0.02)
            if started:
                break
        [job] = await h.get(f"/api/projects/{pid}/jobs")
        assert job["status"] == "running"
        await h.post(f"/api/projects/{pid}/jobs/{job['id']}/cancel", {}, 200)
        await h.idle()
        assert (await h.get(f"/api/projects/{pid}/jobs/{job['id']}"))["status"] == "cancelled"
        assert (await h.get(f"/api/projects/{pid}/workflows/{wid}"))["status"] == "waiting_approval"
        assert "Status: cancelled" in next(iter(seen.values()))[1]
