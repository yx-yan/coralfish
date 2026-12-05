"""Workspace confinement, tool permissions, project isolation, secrets and live-mode consent."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

import pytest
from conftest import Harness, pending, start_goal

from app.services.workspace import Workspace, WorkspaceError
from app.tools import ApprovalRequired, ToolDenied, ToolExecutor, ToolPolicy

ALL = ["workspace.read_file", "workspace.write_note", "workspace.write_file"]


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    w = Workspace(tmp_path / "ws")
    w.ensure()
    return w


@pytest.mark.parametrize("bad", ["../secret.txt", "/etc/passwd", "context/../../x", "~/x", "a\x00b", "", "."])
def test_paths_outside_workspace_are_rejected(ws: Workspace, bad: str):
    with pytest.raises(WorkspaceError):
        ws.resolve(bad)


def test_symlinks_are_rejected(ws: Workspace, tmp_path: Path):
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    os.symlink(outside, ws.root / "context" / "link.txt")
    os.symlink(tmp_path, ws.root / "data" / "dirlink")
    with pytest.raises(WorkspaceError):
        ws.read_text("context/link.txt")
    with pytest.raises(WorkspaceError):
        ws.write_text("data/dirlink/new.txt", "x")
    assert not (tmp_path / "new.txt").exists()
    assert all("link" not in e.path for e in ws.list())


def test_writes_do_not_overwrite_without_flag(ws: Workspace):
    ws.write_text("context/a.md", "one")
    with pytest.raises(WorkspaceError):
        ws.write_text("context/a.md", "two")
    assert ws.read_text("context/a.md")[0] == "one"


def test_top_level_folders_cannot_be_deleted(ws: Workspace):
    with pytest.raises(WorkspaceError):
        ws.delete("documents")


def test_policy_gates_and_denials(ws: Workspace):
    p = ToolPolicy()
    assert p.evaluate("workspace.write_note", {"path": "literature/n.md", "content": "x"}, ALL, ws).action == "allow"
    assert p.evaluate("workspace.write_note", {"path": "documents/n.md", "content": "x"}, ALL, ws).action == "approval"
    assert p.evaluate("workspace.write_file", {"path": "code/a.py", "content": "x"}, ALL, ws).action == "approval"
    ws.write_text("literature/exists.md", "x")
    assert (
        p.evaluate("workspace.write_note", {"path": "literature/exists.md", "content": "y"}, ALL, ws).action
        == "approval"
    )
    assert p.evaluate("shell.exec", {"command": "rm -rf /"}, [*ALL, "shell.exec"], ws).action == "deny"
    assert (
        p.evaluate("workspace.write_file", {"path": "a.md", "content": "x"}, ["workspace.read_file"], ws).action
        == "deny"
    )
    assert p.evaluate("workspace.read_file", {"path": "../../etc/passwd"}, ALL, ws).action == "deny"
    assert p.evaluate("email.send", {}, ALL, ws).action == "deny"


def test_executor_refuses_gated_call_without_approval(ws: Workspace):
    ex = ToolExecutor()
    with pytest.raises(ApprovalRequired):
        ex.execute("workspace.write_file", {"path": "documents/thesis.md", "content": "x"}, ALL, ws)
    assert not ws.exists("documents/thesis.md")
    with pytest.raises(ToolDenied):
        ex.execute("shell.exec", {"command": "ls"}, ALL, ws)
    assert ex.execute("workspace.write_file", {"path": "documents/thesis.md", "content": "x"}, ALL, ws, approved=True)
    assert ws.exists("documents/thesis.md")


async def test_api_rejects_traversal_and_sanitises_uploads(h: Harness):
    pid = await h.project_id()
    for path in ("../../etc/passwd", "/etc/passwd", "context/../../../x"):
        r = await h.client.get(f"/api/projects/{pid}/files/content", params={"path": path})
        assert r.status_code == 403, path
    r = await h.client.post(
        f"/api/projects/{pid}/files", files={"file": ("../../evil.md", b"hi")}, data={"folder": "context"}
    )
    assert r.status_code == 201 and r.json()["path"] == "context/evil.md"
    r = await h.client.post(f"/api/projects/{pid}/files", files={"file": ("x.md", b"hi")}, data={"folder": "../.."})
    assert r.status_code == 403
    r = await h.client.post(
        f"/api/projects/{pid}/files", files={"file": ("evil.md", b"again")}, data={"folder": "context"}
    )
    assert r.status_code == 409
    r = await h.client.get(f"/api/projects/{pid}/files/raw", params={"path": "context/evil.md"})
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment")


async def test_agent_without_permission_cannot_write(h: Harness):
    pid = await h.project_id()
    agents = await h.get(f"/api/projects/{pid}/agents")
    eng = next(a for a in agents if a["handle"] == "engineer")
    r = await h.client.patch(f"/api/projects/{pid}/agents/{eng['id']}", json={"tools": ["workspace.read_file"]})
    assert r.status_code == 200
    r = await h.client.patch(f"/api/projects/{pid}/agents/{eng['id']}", json={"tools": ["shell.exec"]})
    assert r.status_code == 400
    await start_goal(h, pid)
    # The engineer's write_file proposal is denied outright, so no approval is even created for it.
    approvals = await pending(h, pid)
    assert all(a["kind"] == "decision" for a in approvals)
    assert not h.ctx.workspace(pid).exists("documents/problem_formulation.md")
    assert any(e["type"] == "tool.denied" for e in await h.get(f"/api/projects/{pid}/activity"))


async def test_projects_are_isolated(h: Harness):
    pid_a = await h.project_id()
    await start_goal(h, pid_a)
    [req] = await pending(h, pid_a)
    r = await h.post("/api/projects", {"name": "Other"}, 201)
    pid_b = r.json()["id"]

    assert await h.get(f"/api/projects/{pid_b}/tasks") == []
    assert await h.get(f"/api/projects/{pid_b}/approvals") == []
    assert await h.get(f"/api/projects/{pid_b}/memory") == []
    assert not [m for m in await h.get(f"/api/projects/{pid_b}/messages") if m["author_type"] != "system"]
    # A new project folder holds only what ResearchOS writes at creation (ADR 0009).
    files = [f["path"] for f in await h.get(f"/api/projects/{pid_b}/files") if f["type"] == "file"]
    assert sorted(files) == ["README.md", "canvas.json"]
    r = await h.client.get(f"/api/projects/{pid_b}/tasks/{req['task_id']}")
    assert r.status_code == 404
    r = await h.post(f"/api/projects/{pid_b}/approvals/{req['id']}/decision", {"decision": "approve"})
    assert r.status_code == 404
    r = await h.post(f"/api/projects/{pid_b}/workflows/{req['workflow_id']}/cancel")
    assert r.status_code == 404
    assert len(await pending(h, pid_a)) == 1


async def test_api_keys_never_leave_the_backend(tmp_path, caplog):
    secret = "sk-test-SUPERSECRET-1234567890"
    async with Harness(tmp_path, OPENAI_API_KEY=secret, ANTHROPIC_API_KEY=secret + "a") as h:
        pid = await h.project_id()
        settings = await h.client.get("/api/settings")
        assert secret not in settings.text
        assert next(p for p in settings.json()["providers"] if p["id"] == "openai")["configured"] is True
        for url in (f"/api/projects/{pid}", f"/api/projects/{pid}/agents", f"/api/projects/{pid}/dashboard"):
            assert secret not in (await h.client.get(url)).text
        with caplog.at_level(logging.INFO, logger="researchos"):
            logging.getLogger("researchos").info("calling provider with key %s", secret)
        assert secret not in caplog.text and "[REDACTED]" in caplog.text


def test_gitignore_excludes_secrets_and_local_data():
    root = Path(__file__).resolve().parents[2]
    ignored = (root / ".gitignore").read_text()
    for pattern in (".env", "data/", "*.db"):
        assert pattern in ignored
    if (root / ".git").exists():
        tracked = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
        assert ".env" not in tracked
        assert not [t for t in tracked if t.endswith(".db")]


async def test_paid_api_mode_is_off_by_default(h: Harness):
    pid = await h.project_id()
    r = await h.client.patch(f"/api/projects/{pid}", json={"mode": "live", "acknowledge_cloud": True})
    assert r.status_code == 400 and "turned off" in r.json()["detail"]
    r = await h.client.patch(f"/api/projects/{pid}", json={"mode": "local"})
    assert r.status_code == 400 and "planned" in r.json()["detail"]
    settings = await h.get("/api/settings")
    assert settings["allow_paid_api"] is False
    assert {m["id"]: m["available"] for m in settings["modes"]}["live"] is False


async def test_paid_api_mode_needs_opt_in_consent_and_fails_safely_without_keys(tmp_path):
    async with Harness(tmp_path, RESEARCHOS_ALLOW_PAID_API="true") as h:
        pid = await h.project_id()
        r = await h.client.patch(f"/api/projects/{pid}", json={"mode": "live"})
        assert r.status_code == 400 and "cloud" in r.json()["detail"]
        r = await h.client.patch(f"/api/projects/{pid}", json={"mode": "live", "acknowledge_cloud": True})
        assert r.status_code == 200 and r.json()["mode"] == "live"
        wid = await start_goal(h, pid)
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "failed" and "no API key" in wf["error"]
        assert wf["iterations"] == 1  # not retried: missing configuration is not transient
