"""Coding tasks in a git worktree (ADR 0008, step 3), with a stand-in Codex CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Harness, pending
from test_gateway import fake_bin, gateway_env
from test_permissions import scripted
from test_repo import make_repo

from app.gateway.codex_cli import CodexCLIAdapter
from app.providers.base import ChatTurn, CodingRun, ModelRequest
from app.services import worktree


@pytest.fixture
def repo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("repos")
    return make_repo(base / "thesis", base / "outside")


@pytest.fixture
def codex(tmp_path: Path, monkeypatch) -> Path:
    log = tmp_path / "cli-log.jsonl"
    monkeypatch.setenv("FAKE_CLI_LOG", str(log))
    return log


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


# ---- the Codex command line ---------------------------------------------------------------------
def test_coding_argv_confines_reads_writes_and_network():
    run = CodingRun("/data/wt/t1", ["/opt/env"], "/data/wt/t1.tmp", ["/opt/env/bin", "/usr/bin"], ["/data/wt/t1/src"])
    argv, _, _ = CodexCLIAdapter(gateway=None).build(  # type: ignore[arg-type]
        "/bin/codex", ModelRequest("SYS", [ChatTurn("user", "fix it")], "", coding=run), "/data/wt/t1"
    )
    joined = " ".join(argv)
    assert "--sandbox" not in argv  # it would replace the permission profile
    assert argv[argv.index("-C") + 1] == "/data/wt/t1"
    assert 'default_permissions="researchos"' in argv and 'approval_policy="never"' in argv
    assert '":root"="deny"' in joined and '"/opt/env"="read"' in joined and '"/data/wt/t1.tmp"="write"' in joined
    assert '":tmpdir"="deny"' in joined and '":slash_tmp"="deny"' in joined
    assert "permissions.researchos.network={enabled=false}" in argv
    assert 'shell_environment_policy.inherit="none"' in argv
    assert 'PYTHONPATH="/data/wt/t1/src"' in joined and 'HOME="/data/wt/t1.tmp"' in joined
    # A text task keeps the read-only sandbox in an empty folder.
    argv, _, _ = CodexCLIAdapter(gateway=None).build(  # type: ignore[arg-type]
        "/bin/codex", ModelRequest("SYS", [ChatTurn("user", "hi")], ""), "/tmp/x"
    )
    assert argv[argv.index("--sandbox") + 1] == "read-only" and "-C" not in argv


def test_worktree_check_keeps_allowed_changes_and_discards_the_rest(repo_dir: Path, tmp_path: Path):
    info = worktree.create(repo_dir, tmp_path / "wts", "researchos/wf-1-t1")
    wt = Path(info["worktree"])
    (wt / "src" / "pkg" / "model.py").write_text("def reward(x):\n    return x\n")
    (wt / "src" / "pkg" / "new.py").write_text("NEW = 1\n")
    (wt / "README.md").write_text("rewritten\n")
    (wt / "src" / "pkg" / "link.py").symlink_to("/etc/hosts")
    result = worktree.check_and_commit(wt, lambda p: p.startswith("src/"), "test commit")
    assert sorted(result["files"]) == ["src/pkg/model.py", "src/pkg/new.py"]
    assert {r["path"]: r["reason"] for r in result["rejected"]} == {
        "README.md": "outside the task's write permission",
        "src/pkg/link.py": "symbolic links are not allowed",
    }
    assert (wt / "README.md").read_text() == "# Thesis repo\n\nPPO versus MPC.\n"  # restored
    assert not (wt / "src" / "pkg" / "link.py").exists()
    assert git(wt, "status", "--porcelain") == ""
    assert git(repo_dir, "log", "--format=%an %s", "-1", "researchos/wf-1-t1") == "ResearchOS test commit\n"
    # The owner's working copy and branch are untouched.
    assert (repo_dir / "src" / "pkg" / "model.py").read_text().endswith("# SIGN CHECK\n")
    assert git(repo_dir, "rev-parse", "--abbrev-ref", "HEAD").strip() in ("master", "main")
    stat, text = worktree.diff(wt, info["base"])
    assert "src/pkg/model.py" in stat and "+    return x" in text
    # Reused when the task resumes.
    assert worktree.create(repo_dir, tmp_path / "wts", "researchos/wf-1-t1")["worktree"] == str(wt)


def test_commits_never_run_repository_hooks(repo_dir: Path, tmp_path: Path):
    hooks = repo_dir / ".githooks"
    hooks.mkdir()
    marker = tmp_path / "hook-ran"
    (hooks / "pre-commit").write_text(f"#!/bin/sh\ntouch {marker}\n")
    (hooks / "pre-commit").chmod(0o755)
    git(repo_dir, "config", "core.hooksPath", ".githooks")
    info = worktree.create(repo_dir, tmp_path / "wts", "researchos/wf-2-t1")
    wt = Path(info["worktree"])
    (wt / "src" / "pkg" / "model.py").write_text("x = 1\n")
    assert worktree.check_and_commit(wt, lambda p: True, "no hooks")["commit"]
    assert not marker.exists()


# ---- a workflow ----------------------------------------------------------------------------------
async def coding_project(h: Harness, repo_dir: Path, write_scope: list[str]) -> str:
    assert (await h.post("/api/gateway/codex_cli/probe")).json()["result"]["ok"]
    await h.post("/api/gateway/codex_cli/extra-usage", {"acknowledged": True})
    pid = await h.project_id()
    for a in await h.get(f"/api/projects/{pid}/agents"):
        await h.client.patch(f"/api/projects/{pid}/agents/{a['id']}", json={"cli": "codex_cli"})
    r = await h.client.patch(
        f"/api/projects/{pid}",
        json={
            "mode": "subscription",
            "repo_path": str(repo_dir),
            "repo_python": sys.executable,
            "repo_pythonpath": ["src"],
            "permissions": {"repo.write": {"level": "delegate", "scope": write_scope}},
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["repo_settings"]["pythonpath"] == ["src"]
    return pid


def coding_plan():
    from app.orchestration.prompts import PermissionRequest, Plan, PlannedTask

    return Plan(
        tasks=[
            PlannedTask(
                key="T1",
                title="Fix the reward sign",
                assignee="engineer",
                permissions=[PermissionRequest(capability="repo.write", scope=["src/**"], reason="fix it")],
            )
        ]
    )


def scripted_plan(h: Harness, plan) -> None:
    """Replace only the plan call; every other call goes to the configured CLI (the fake Codex)."""
    from app.models import Message

    original = h.ctx.engine._call

    async def fake(**kw):
        if kw["purpose"] != "plan":
            return await original(**kw)
        with h.ctx.tx() as s:
            m = Message(
                project_id=kw["project_id"],
                workflow_id=kw["workflow_id"],
                author_type="agent",
                agent_id=kw["agent_id"],
                kind="plan",
                content="plan",
            )
            s.add(m)
            s.flush()
            return "plan", plan, m.id

    h.ctx.engine._call = fake  # type: ignore[method-assign]


async def test_a_coding_task_commits_its_change_on_a_branch(tmp_path, repo_dir, codex, monkeypatch):
    from sqlalchemy import select

    from app.models import Task

    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x\n"}))
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo_dir, ["src/**"])
        scripted_plan(h, coding_plan())
        h.ctx.gateway._enabled_cache.clear()  # as right after a restart: nobody opened the gateway status
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wid = r.json()["workflow"]["id"]
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf  # the proposal waits for the human

        with h.ctx.tx() as s:
            t1 = s.scalars(select(Task).where(Task.workflow_id == wid)).one()
            code = t1.output_data["code"]
        assert code["files"] == ["src/pkg/model.py"] and code["rejected"] == [] and code["commit"]
        wt = Path(code["worktree"])
        assert wt.is_relative_to(h.ctx.settings.data_dir / "worktrees")
        assert git(repo_dir, "show", f"{code['branch']}:src/pkg/model.py") == "def reward(x):\n    return x\n"
        assert (repo_dir / "src" / "pkg" / "model.py").read_text().endswith("# SIGN CHECK\n")

        runs = [json.loads(x) for x in codex.read_text().splitlines()]
        coding_runs = [r for r in runs if "-C" in r["argv"]]
        assert len(coding_runs) == 1 and coding_runs[0]["cwd"] == str(wt)
        argv = coding_runs[0]["argv"]
        assert "--sandbox" not in argv and 'default_permissions="researchos"' in argv
        assert sys.executable not in " ".join(argv)  # the prefix is granted, not the binary path
        assert "Edit only files matching: src/**" in coding_runs[0]["prompt"]
        # Coding rules, not the text-task rule that only allows proposing tool calls.
        assert "do the work, do not only propose it" in coding_runs[0]["prompt"]
        assert "only *propose* tool calls" not in coding_runs[0]["prompt"]
        assert "JSON schema for this reply (code_task)" in coding_runs[0]["prompt"]
        # The reviewer saw the diff.
        reviews = [r for r in runs if "Review your teammates" in r["prompt"]]
        assert reviews and "+    return x" in reviews[0]["prompt"]
        # Approving the proposal writes the report, with the branches listed by the platform.
        [decision] = [a for a in await pending(h, pid) if a["kind"] == "decision"]
        await h.post(f"/api/projects/{pid}/approvals/{decision['id']}/decision", {"decision": "approve"}, 200)
        await h.idle()
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        report = h.ctx.workspace(pid).read_text(wf["report_path"])[0]
        assert "## Code changes (added by ResearchOS)" in report and code["branch"] in report


async def test_a_change_outside_the_grant_is_discarded_and_fails_the_task(tmp_path, repo_dir, codex, monkeypatch):
    from sqlalchemy import select

    from app.models import Task

    edits = {"src/pkg/model.py": "def reward(x):\n    return x\n", "README.md": "pwned\n"}
    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps(edits))
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo_dir, ["src/**"])
        scripted_plan(h, coding_plan())
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wid = r.json()["workflow"]["id"]
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "failed" and "README.md" in (wf["error"] or ""), wf
        with h.ctx.tx() as s:
            t1 = s.scalars(select(Task).where(Task.workflow_id == wid)).one()
            code = t1.output_data["code"]
            assert t1.status == "failed"
        assert code["rejected"] == [{"path": "README.md", "reason": "outside the task's write permission"}]
        assert code["files"] == ["src/pkg/model.py"]  # the allowed part stays on the branch for inspection
        assert git(repo_dir, "show", f"{code['branch']}:README.md") == "# Thesis repo\n\nPPO versus MPC.\n"
        assert (Path(code["worktree"]) / "README.md").read_text() == "# Thesis repo\n\nPPO versus MPC.\n"


async def test_coding_needs_codex_otherwise_the_task_only_describes_changes(h: Harness, repo_dir: Path):
    from app.orchestration.prompts import TaskResult

    pid = await h.project_id()  # Mock mode: no coding agent available
    await h.client.patch(
        f"/api/projects/{pid}",
        json={"repo_path": str(repo_dir), "permissions": {"repo.write": {"level": "delegate", "scope": ["src/**"]}}},
    )
    seen = scripted(h, coding_plan(), lambda prompt, n: TaskResult(summary="described"))
    await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
    await h.idle()
    [prompts_] = seen.values()
    assert "may not change code here" in prompts_[0] and "not in Subscription mode" in prompts_[0]
    assert not (h.ctx.settings.data_dir / "worktrees").exists()


async def test_a_coding_task_that_changes_nothing_fails(tmp_path, repo_dir, codex, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_EDITS", "{}")
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo_dir, ["src/**"])
        scripted_plan(h, coding_plan())
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wf = await h.get(f"/api/projects/{pid}/workflows/{r.json()['workflow']['id']}")
        assert wf["status"] == "failed" and "without changing any file" in (wf["error"] or ""), wf
        runs = [json.loads(x) for x in codex.read_text().splitlines()]
        assert not any("Review your teammates" in r["prompt"] for r in runs)  # no review of nothing


# ---- Claude Code as the coding agent (ADR 0008 step 5) -------------------------------------------
def test_claude_coding_argv_is_restricted_to_file_tools():
    from app.gateway.claude_code import ClaudeCodeAdapter

    run = CodingRun("/data/wt/t1", ["/opt/env"], "/data/wt/t1.tmp", ["/opt/env/bin"], [])
    argv, _, env = ClaudeCodeAdapter(gateway=None).build(  # type: ignore[arg-type]
        "/bin/claude", ModelRequest("RULES", [ChatTurn("user", "fix it")], "", coding=run), "/data/wt/t1"
    )
    assert "--restricted" in argv and argv[argv.index("--tools") + 1] == "Read,Edit,Write,Glob,Grep"
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    assert argv[argv.index("--permission-prompts") + 1] == "none"
    assert argv[argv.index("--append-system-prompt") + 1] == "RULES" and "--system-prompt" not in argv
    assert "--safe-mode" in argv and "--strict-mcp-config" in argv
    joined = " ".join(argv)
    for forbidden in ("--dangerously-skip-permissions", "bypassPermissions", "--add-dir", "--bare", "Bash", "Web"):
        assert forbidden not in joined
    # A text task still has no tools at all.
    argv, _, _ = ClaudeCodeAdapter(gateway=None).build(  # type: ignore[arg-type]
        "/bin/claude", ModelRequest("SYS", [ChatTurn("user", "hi")], ""), "/tmp/x"
    )
    assert argv[argv.index("--tools") + 1] == "" and "--restricted" not in argv


async def test_a_claude_code_coding_task_commits_and_researchos_runs_its_tests(tmp_path, repo_dir, codex, monkeypatch):
    from sqlalchemy import select

    from app.models import Task
    from app.orchestration.prompts import PermissionRequest, Plan, PlannedTask
    from app.services import jobs

    monkeypatch.setenv("FAKE_CLAUDE_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x\n"}))
    monkeypatch.setattr(jobs, "available", lambda: (True, ""))
    monkeypatch.setattr(jobs, "run", lambda spec, cancel=None: jobs.JobResult("succeeded", 0, 0.1, 5.0, "3 passed", ""))
    async with Harness(tmp_path / "data", **gateway_env(tmp_path)) as h:
        assert (await h.post("/api/gateway/claude_code/probe")).json()["result"]["ok"]
        pid = await h.project_id()
        for a in await h.get(f"/api/projects/{pid}/agents"):
            await h.client.patch(f"/api/projects/{pid}/agents/{a['id']}", json={"cli": "claude_code"})
        r = await h.client.patch(
            f"/api/projects/{pid}",
            json={
                "mode": "subscription",
                "repo_path": str(repo_dir),
                "repo_python": sys.executable,
                "repo_test_commands": {"unit": "{python} -m pytest -q"},
                "permissions": {"repo.write": {"level": "delegate", "scope": ["src/**"]}},
            },
        )
        assert r.status_code == 200, r.text
        plan = Plan(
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
        scripted_plan(h, plan)
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wid = r.json()["workflow"]["id"]
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf
        with h.ctx.tx() as s:
            code = s.scalars(select(Task).where(Task.workflow_id == wid)).one().output_data["code"]
        assert code["files"] == ["src/pkg/model.py"] and code["commit"]
        assert code["tests"][0]["status"] == "succeeded"
        assert git(repo_dir, "show", f"{code['branch']}:src/pkg/model.py") == "def reward(x):\n    return x\n"
        runs = [json.loads(x) for x in codex.read_text().splitlines()]
        [coding] = [r for r in runs if "--restricted" in r["argv"]]
        assert coding["cwd"] == code["worktree"]
        assert (
            "cannot run commands or tests" in coding["prompt"]
            and "Edit only files matching: src/**" in coding["prompt"]
        )
        assert not any(r["anthropic_key"] for r in runs)


async def test_branches_diff_and_removal(tmp_path, repo_dir, codex, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x\n"}))
    env = {**gateway_env(tmp_path), "RESEARCHOS_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    async with Harness(tmp_path / "data", **env) as h:
        pid = await coding_project(h, repo_dir, ["src/**"])
        scripted_plan(h, coding_plan())
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wid = r.json()["workflow"]["id"]
        [b] = await h.get(f"/api/projects/{pid}/branches")
        assert b["files"] == ["src/pkg/model.py"] and b["present"] and not b["removed"] and b["commit"]
        d = await h.get(f"/api/projects/{pid}/tasks/{b['task_id']}/diff")
        assert "+    return x" in d["diff"] and "src/pkg/model.py" in d["diffstat"]
        # Not while the workflow still waits for the human's decision.
        await h.post(f"/api/projects/{pid}/tasks/{b['task_id']}/branch/remove", {}, 409)
        await h.post(f"/api/projects/{pid}/workflows/{wid}/cancel", {}, 200)
        await h.idle()
        r = await h.post(f"/api/projects/{pid}/tasks/{b['task_id']}/branch/remove", {}, 200)
        assert len(r.json()["removed"]) == 2
        assert git(repo_dir, "branch", "--list", b["branch"]).strip() == ""
        assert "researchos" not in git(repo_dir, "worktree", "list")
        [b] = await h.get(f"/api/projects/{pid}/branches")
        assert b["removed"] and not b["present"]
        assert (repo_dir / "src" / "pkg" / "model.py").read_text().endswith("# SIGN CHECK\n")  # owner's copy intact


def test_removal_never_deletes_other_branches(repo_dir: Path, tmp_path: Path):
    with pytest.raises(worktree.WorktreeError):
        worktree.remove(repo_dir, tmp_path / "nowhere", "main")
