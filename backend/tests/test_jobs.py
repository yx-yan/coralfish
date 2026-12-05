"""Sandboxed test jobs (ADR 0008, step 4).

The sandbox tests start real processes under `sandbox-exec` and run only on macOS. They make no
model calls and touch nothing outside pytest's temporary folders; the network checks only try to
connect and expect a refusal.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
from conftest import Harness
from test_coding import coding_project, git, repo_dir  # noqa: F401 - fixture
from test_gateway import fake_bin, gateway_env

from app.services import jobs
from app.services.repo import RepoError, validate_data_dirs, validate_test_commands

macos = pytest.mark.skipif(not jobs.available()[0], reason="needs the macOS sandbox")
PY = sys.executable


# ---- settings -------------------------------------------------------------------------------------
def test_test_commands_are_argv_lists_with_python_as_the_only_placeholder():
    out = validate_test_commands({"unit": "{python} -m pytest -q 'tests/a b.py'", "sh": "/bin/echo hi"})
    assert out == {"unit": ["{python}", "-m", "pytest", "-q", "tests/a b.py"], "sh": ["/bin/echo", "hi"]}
    for bad in (
        {"Unit": "{python} x"},  # name
        {"unit": "pytest -q"},  # not absolute, not {python}
        {"unit": "{python} {config}"},  # agents never fill arguments
        {"unit": "/no/such/binary"},
        {"unit": "{python} 'unclosed"},
    ):
        with pytest.raises(RepoError):
            validate_test_commands(bad)


def test_data_folders_never_include_home_hidden_folders_or_the_repository(tmp_path: Path):
    data = tmp_path / "datasets"
    data.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    assert validate_data_dirs([str(data)], [repo]) == [str(data.resolve())]
    for bad in (str(Path.home()), "/", str(repo), str(tmp_path), "relative/path", str(tmp_path / "missing")):
        with pytest.raises(RepoError):
            validate_data_dirs([bad], [repo])
    hidden = Path.home() / ".ssh"
    if hidden.is_dir():
        with pytest.raises(RepoError, match="hidden folder"):
            validate_data_dirs([str(hidden)], [])


def test_profile_denies_network_and_limits_reads_and_writes(tmp_path: Path):
    (tmp_path / "wt").mkdir()
    (tmp_path / "out").mkdir()
    text = jobs.profile(str(tmp_path / "wt"), ["/opt/env"], [str(tmp_path / "out")])
    assert "(deny network*)" in text and "(deny file-write*)" in text
    real = str((tmp_path / "out").resolve())
    assert f'(allow file-write* (subpath "{real}")' in text
    assert '(deny file-read* (subpath "/Users")' in text
    assert '(subpath "/opt/env")' in text and '(literal "/opt")' in text  # stat only on ancestors
    with pytest.raises(jobs.JobError):
        jobs.profile('/tmp/x"y', [], [])


# ---- the sandbox (macOS only) ---------------------------------------------------------------------
def job(tmp_path: Path, code: str, **limits) -> jobs.JobResult:
    wt = tmp_path / "wt"
    wt.mkdir(exist_ok=True)
    spec = jobs.JobSpec(
        argv=[PY, "-c", code],
        cwd=wt,
        out_dir=tmp_path / "out",
        readable=[sys.prefix, sys.base_prefix],
        limits=jobs.JobLimits(**limits),
    )
    return jobs.run(spec)


@macos
def test_a_job_reads_its_worktree_and_writes_only_its_output_folder(tmp_path: Path):
    secret = tmp_path / "secret.txt"
    secret.write_text("token")
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt" / "data.txt").write_text("worktree file")
    code = f"""
import os
print(open('data.txt').read())
for path in ({str(secret)!r}, {str(Path.home() / ".zshrc")!r}):
    try: open(path).read(); print('READ', path)
    except OSError as e: print('denied read', e.errno)
for path in ('new.txt', {str(tmp_path / "escape.txt")!r}, '/tmp/researchos-escape'):
    try: open(path, 'w').write('x'); print('WROTE', path)
    except OSError as e: print('denied write', e.errno)
open(os.path.join(os.environ['TMPDIR'], 'scratch'), 'w').write('ok')
print('tmp ok')
"""
    r = job(tmp_path, code)
    assert r.status == "succeeded", r.log_tail
    assert "worktree file" in r.log_tail and "tmp ok" in r.log_tail
    assert "READ" not in r.log_tail and "WROTE" not in r.log_tail
    assert r.log_tail.count("denied write") == 3
    assert not (tmp_path / "wt" / "new.txt").exists() and not (tmp_path / "escape.txt").exists()


@macos
def test_sandbox_variables_win_over_human_set_ones(tmp_path: Path):
    wt = tmp_path / "wt"
    wt.mkdir()
    spec = jobs.JobSpec(
        argv=[PY, "-c", "import os; print(os.environ['RUNS'], os.environ['HOME'].endswith('/tmp'))"],
        cwd=wt,
        out_dir=tmp_path / "out",
        readable=[sys.prefix, sys.base_prefix],
        env={"RUNS": "here", "HOME": "/Users/someone"},
    )
    r = jobs.run(spec)
    assert r.status == "succeeded" and "here True" in r.log_tail, r.log_tail


@macos
def test_a_job_has_no_network_not_even_loopback(tmp_path: Path):
    code = """
import socket
for host in ("127.0.0.1", "1.1.1.1"):
    s = socket.socket(); s.settimeout(3)
    print(host, s.connect_ex((host, 443)))
"""
    r = job(tmp_path, code)
    assert "127.0.0.1 1" in r.log_tail and "1.1.1.1 1" in r.log_tail  # EPERM, refused by the sandbox


@macos
def test_limits_stop_a_job(tmp_path: Path):
    r = job(tmp_path, "import time; time.sleep(30)", wall_s=1.0)
    assert r.status == "timeout" and r.duration_s < 5
    r = job(tmp_path, "while True: pass", cpu_s=1)
    assert r.status == "failed" and "CPU time" in r.log_tail
    hog = "b = bytearray(600 * 1024 * 1024); b[::4096] = b'x' * len(b[::4096]); import time; time.sleep(10)"
    r = job(tmp_path, hog, mem_mb=300)
    assert r.status == "memory" and r.peak_mem_mb > 300
    r = job(tmp_path, "open('/dev/null'); [open('/dev/null') for _ in range(200)]", open_files=64)
    assert r.status == "failed" and "Too many open files" in r.log_tail


@macos
def test_a_process_that_leaves_the_group_is_still_killed(tmp_path: Path):
    marker = "researchos-escapee-" + str(time.time_ns())
    code = f"""
import subprocess, sys, time
subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)  # {marker}'],
                 start_new_session=True, env={{}})
time.sleep(1.0)
"""
    r = job(tmp_path, code)
    assert r.status == "succeeded" and r.stray_killed >= 1
    time.sleep(0.3)
    assert marker not in " ".join(str(p) for p in jobs._ps())  # noqa: SLF001
    import subprocess

    assert subprocess.run(["pgrep", "-f", marker], capture_output=True).returncode == 1


# ---- a coding workflow with tests.run ---------------------------------------------------------------
def plan_with_tests():
    from app.orchestration.prompts import PermissionRequest, Plan, PlannedTask

    return Plan(
        tasks=[
            PlannedTask(
                key="T1",
                title="Fix the reward sign",
                assignee="engineer",
                permissions=[
                    PermissionRequest(capability="repo.write", scope=["src/**"], reason="fix it"),
                    PermissionRequest(capability="tests.run", scope=["unit"], reason="check it"),
                ],
            )
        ]
    )


async def run_workflow(tmp_path: Path, repo: Path, monkeypatch, commands: dict[str, str]):
    from sqlalchemy import select
    from test_coding import scripted_plan

    from app.models import Task

    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x\n"}))
    monkeypatch.setenv("FAKE_CLI_LOG", str(tmp_path / "cli-log.jsonl"))
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo, ["src/**"])
        r = await h.client.patch(f"/api/projects/{pid}", json={"repo_test_commands": commands})
        assert r.status_code == 200, r.text
        scripted_plan(h, plan_with_tests())
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wid = r.json()["workflow"]["id"]
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        with h.ctx.tx() as s:
            task = s.scalars(select(Task).where(Task.workflow_id == wid)).one()
            code = task.output_data["code"]
        runs = [json.loads(x) for x in (tmp_path / "cli-log.jsonl").read_text().splitlines()]
        return wf, code, runs, h.ctx.settings.data_dir


async def test_tests_run_after_the_commit_and_the_reviewer_sees_the_result(tmp_path, repo_dir, monkeypatch):  # noqa: F811
    seen = []

    def fake_run(spec, cancel=None):
        seen.append(spec)
        return jobs.JobResult("failed", 1, 0.5, 12.0, "1 failed, 2 passed", str(spec.out_dir / "output.log"))

    monkeypatch.setattr(jobs, "available", lambda: (True, ""))
    monkeypatch.setattr(jobs, "run", fake_run)
    commands = {"unit": "{python} -m pytest -q", "slow": "{python} -m pytest -q -m slow"}
    wf, code, runs, data_dir = await run_workflow(tmp_path, repo_dir, monkeypatch, commands)
    assert wf["status"] == "waiting_approval", wf  # failing tests do not fail the task
    [spec] = seen  # only the granted command ran
    assert spec.argv == [PY, "-m", "pytest", "-q"] and spec.cwd == Path(code["worktree"])
    assert spec.out_dir.is_relative_to(data_dir / "jobs")
    assert sys.prefix in spec.readable and spec.pythonpath == [str(Path(code["worktree"]) / "src")]
    assert code["tests"][0]["command"] == "unit" and code["tests"][0]["status"] == "failed"
    coding = next(r for r in runs if "-C" in r["argv"])
    assert "ResearchOS runs these test commands on your branch" in coding["prompt"] and "unit" in coding["prompt"]
    review = next(r for r in runs if "Review your teammates" in r["prompt"])
    assert "Tests run by ResearchOS on this branch (observed" in review["prompt"]
    assert "`unit`: failed (exit code 1" in review["prompt"] and "1 failed, 2 passed" in review["prompt"]


async def test_without_the_sandbox_tests_are_reported_as_unavailable(tmp_path, repo_dir, monkeypatch):  # noqa: F811
    monkeypatch.setattr(jobs, "available", lambda: (False, "no sandbox here"))
    wf, code, _, _ = await run_workflow(tmp_path, repo_dir, monkeypatch, {"unit": "{python} -m pytest -q"})
    assert wf["status"] == "waiting_approval", wf
    assert code["tests"] == [
        {
            "command": "unit",
            "argv": ["{python}", "-m", "pytest", "-q"],
            "status": "unavailable",
            "log_tail": "no sandbox here",
        }
    ]


@macos
async def test_a_real_sandboxed_test_run_on_the_task_branch(tmp_path, repo_dir, monkeypatch):  # noqa: F811
    check = "{python} -c 'from pkg.model import reward; assert reward(2) == 2; print(\"reward ok\")'"
    wf, code, _, _ = await run_workflow(tmp_path, repo_dir, monkeypatch, {"unit": check})
    assert wf["status"] == "waiting_approval", wf
    [t] = code["tests"]
    assert t["status"] == "succeeded" and t["exit_code"] == 0 and "reward ok" in t["log_tail"], t
    assert git(Path(code["worktree"]), "status", "--porcelain") == ""  # the job wrote nothing there
