"""In-place projects (ADR 0011): an existing folder opened as the project and worked on directly."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Harness
from test_coding import coding_plan, scripted_plan
from test_gateway import fake_bin, gateway_env
from test_repo import make_repo

from app.services import projects as folders
from app.services import stage
from app.services.workspace import Workspace, WorkspaceError
from app.tools import ToolPolicy


@pytest.fixture
def repo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("repos")
    return make_repo(base / "thesis", base / "outside")


@pytest.fixture
def plain_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("folders") / "essay"
    (root / "drafts").mkdir(parents=True)
    (root / "drafts" / "intro.md").write_text("# Intro\n")
    (root / "canvas.json").write_text('{"mine": true}\n')  # the owner's own file, not Coralfish's canvas
    (root / "node_modules" / "x").mkdir(parents=True)
    (root / "node_modules" / "x" / "index.js").write_text("//\n")
    return root.resolve()


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


async def open_folder(h: Harness, folder: Path, status: int = 201):
    r = await h.post("/api/projects", {"name": "Essay", "placement": "folder", "folder_path": str(folder)}, status)
    return r.json()


# ---- which folders can be opened ------------------------------------------------------------------
def test_refused_folders(tmp_path: Path, plain_dir: Path):
    data = tmp_path / "data"
    data.mkdir()
    bad = [
        str(Path.home()),
        "/",
        "relative/path",
        str(tmp_path / "missing"),
        str(data),  # Coralfish's data
        str(tmp_path),  # contains Coralfish's data: agents could read the database
        str(folders.REPO_ROOT),
        str(folders.REPO_ROOT / "backend"),
    ]
    (plain_dir / ".git").mkdir()
    bad.append(str(plain_dir / ".git"))
    os.symlink(plain_dir, tmp_path / "link")
    bad.append(str(tmp_path / "link"))
    for raw in bad:
        with pytest.raises(folders.ProjectFolderError):
            folders.check_open_folder(raw, data_dir=data)
    assert folders.check_open_folder(str(plain_dir), data_dir=data) == plain_dir


# ---- opening a folder -----------------------------------------------------------------------------
async def test_open_a_plain_folder_in_place(h: Harness, plain_dir: Path):
    before = sorted(p.name for p in plain_dir.iterdir())
    preview = await h.get(f"/api/projects/folder-preview?placement=folder&folder_path={plain_dir}")
    assert preview["ok"] and preview["path"] == str(plain_dir) and preview["git"] is False
    p = await open_folder(h, plain_dir)
    assert p["folder"]["placement"] == "folder" and p["folder"]["path"] == str(plain_dir)
    assert p["repo_path"] is None
    # Only .coralfish/ was added: no README, no fixed subfolders, the owner's canvas.json untouched.
    assert sorted(x.name for x in plain_dir.iterdir()) == sorted([*before, ".coralfish"])
    assert (plain_dir / "canvas.json").read_text() == '{"mine": true}\n'
    marker = json.loads((plain_dir / ".coralfish" / "project.json").read_text())
    assert marker["id"] == p["id"] and marker["placement"] == "folder"
    assert (plain_dir / ".coralfish" / ".gitignore").read_text().strip().endswith("*")
    canvas = await h.get(f"/api/projects/{p['id']}/canvas")
    assert canvas["canvas"]["boards"]["root"]["title"] == "Essay"
    r = await h.client.put(
        f"/api/projects/{p['id']}/canvas", json={"version": canvas["version"], "canvas": canvas["canvas"]}
    )
    assert r.status_code == 200, r.text
    assert (plain_dir / "canvas.json").read_text() == '{"mine": true}\n'
    # The files panel shows the folder as it is, without installed dependencies.
    files = {f["path"] for f in await h.get(f"/api/projects/{p['id']}/files")}
    assert {"drafts", "drafts/intro.md", "canvas.json"} <= files
    assert not any(f.startswith(("node_modules", ".coralfish")) for f in files)
    # The same folder cannot be opened twice.
    await open_folder(h, plain_dir, 409)


async def test_open_a_git_folder_keeps_git_status_clean(h: Harness, repo_dir: Path):
    status = git(repo_dir, "status", "--porcelain")
    p = await open_folder(h, repo_dir)
    assert p["repo_path"] == str(repo_dir)
    agents = await h.get(f"/api/projects/{p['id']}/agents")
    assert all("repo.read_file" in a["tools"] for a in agents)
    assert git(repo_dir, "status", "--porcelain") == status
    r = await h.client.patch(f"/api/projects/{p['id']}", json={"repo_path": ""})
    assert r.status_code == 400  # the folder is its repository


async def test_workspace_writes_in_place_but_never_into_git_or_coralfish(h: Harness, repo_dir: Path):
    p = await open_folder(h, repo_dir)
    ws = h.ctx.workspace(p["id"])
    assert ws.in_place
    assert ws.write_text("canvas.json", "{}") == "canvas.json"  # an ordinary file here
    for rel in (".git/config", "src/.git/x", ".coralfish/project.json", "../outside.txt", "link.txt"):
        with pytest.raises(WorkspaceError):
            ws.write_text(rel, "x", overwrite=True)


# ---- the policy: the repo.write ceiling decides --------------------------------------------------
def test_in_place_writes_follow_the_ceiling(repo_dir: Path):
    ws = Workspace(repo_dir, in_place=True)
    policy = ToolPolicy()
    tools = ["workspace.read_file", "workspace.write_note", "workspace.write_file"]
    note = {"path": "notes/plan.md", "content": "x"}
    existing = {"path": "src/pkg/model.py", "content": "x"}

    def decide(tool, args, level, scope):
        return policy.evaluate(tool, args, tools, ws, {"repo.write": {"level": level, "scope": scope}})

    d = decide("workspace.write_file", existing, "delegate", ["**"])
    assert d.action == "allow" and d.overwrite  # inside the delegated scope: at once, even an overwrite
    assert decide("workspace.write_note", note, "delegate", ["notes/**"]).action == "allow"
    assert decide("workspace.write_note", existing, "delegate", ["notes/**"]).action == "approval"
    assert decide("workspace.write_note", note, "ask", ["**"]).action == "approval"
    assert decide("workspace.write_note", note, "off", ["**"]).action == "deny"
    assert policy.evaluate("workspace.write_note", note, tools, ws).action == "approval"  # no ceiling known
    for secret in (".env", "client_secret.json", "keys/id_rsa"):
        assert decide("workspace.read_file", {"path": secret}, "delegate", ["**"]).action == "deny"
        assert decide("workspace.write_note", {"path": secret, "content": "x"}, "delegate", ["**"]).action == "deny"
    assert decide("workspace.read_file", {"path": "README.md"}, "off", []).action == "allow"


async def test_an_agent_write_lands_in_the_folder(h: Harness, plain_dir: Path):
    p = await open_folder(h, plain_dir)
    ws = h.ctx.workspace(p["id"])
    ceil = {"repo.write": {"level": "delegate", "scope": ["drafts/**"]}}
    tools = ["workspace.write_note"]
    out = h.ctx.tools.execute(
        "workspace.write_note", {"path": "drafts/intro.md", "content": "# New\n"}, tools, ws, ceil=ceil
    )
    assert out == "Wrote drafts/intro.md" and (plain_dir / "drafts" / "intro.md").read_text() == "# New\n"


# ---- the stage ------------------------------------------------------------------------------------
def test_stage_copies_what_an_agent_may_see(repo_dir: Path, tmp_path: Path):
    code = stage.create(repo_dir, tmp_path / "stage", "coralfish/wf-t1")
    st = Path(code["worktree"])
    assert (st / "src" / "pkg" / "model.py").is_file() and (st / "notes.md").is_file()
    for hidden in (".env", "client_secret.json", "runs/result.csv", "link.txt", ".coralfish"):
        assert not (st / hidden).exists(), hidden
    assert git(st, "status", "--porcelain") == ""


def test_stage_apply_writes_changes_and_leaves_conflicts(repo_dir: Path, tmp_path: Path):
    from app.services import worktree

    code = stage.create(repo_dir, tmp_path / "stage", "coralfish/wf-t1")
    st = Path(code["worktree"])
    (st / "src" / "pkg" / "model.py").write_text("def reward(x):\n    return x\n")
    (st / "notes.md").unlink()
    (st / "src" / "new.py").write_text("y = 2\n")
    (st / "README.md").write_text("agent\n")
    res = worktree.check_and_commit(st, lambda p: True, "t")
    (repo_dir / "README.md").write_text("the owner edited this meanwhile\n")
    out = stage.apply(st, code["base"], res["files"], Workspace(repo_dir, in_place=True))
    assert sorted(out["applied"]) == ["notes.md", "src/new.py", "src/pkg/model.py"]
    assert out["conflicts"] == [{"path": "README.md", "reason": "changed in your folder while the agent worked"}]
    assert (repo_dir / "src" / "pkg" / "model.py").read_text() == "def reward(x):\n    return x\n"
    assert (repo_dir / "src" / "new.py").read_text() == "y = 2\n" and not (repo_dir / "notes.md").exists()
    assert (repo_dir / "README.md").read_text() == "the owner edited this meanwhile\n"


def test_two_tasks_writing_the_same_file_never_overwrite_each_other(repo_dir: Path, tmp_path: Path, monkeypatch):
    import threading

    from app.services import worktree

    jobs = []
    for name in ("one", "two"):
        code = stage.create(repo_dir, tmp_path / name, f"coralfish/{name}")
        st = Path(code["worktree"])
        (st / "README.md").write_text(f"{name}\n")
        jobs.append((st, code["base"], worktree.check_and_commit(st, lambda p: True, name)["files"]))

    both = threading.Barrier(2)
    compare = stage._blob_id

    def compare_together(data: bytes) -> str:
        try:
            both.wait(timeout=0.5)  # without a lock, both compare before either writes
        except threading.BrokenBarrierError:
            pass
        return compare(data)

    monkeypatch.setattr(stage, "_blob_id", compare_together)
    out = {}
    ws = Workspace(repo_dir, in_place=True)
    threads = [threading.Thread(target=lambda j=j: out.update({j[0].name: stage.apply(*j, ws)})) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    [winner] = [n for n, r in out.items() if r["applied"] == ["README.md"]]
    [loser] = [n for n, r in out.items() if r["conflicts"]]
    assert winner != loser and (repo_dir / "README.md").read_text() == f"{winner}\n"


# ---- a coding task, end to end --------------------------------------------------------------------
async def test_a_coding_task_edits_the_folder_in_place(tmp_path, repo_dir, monkeypatch):
    from sqlalchemy import select

    from app.models import Task

    monkeypatch.setenv("FAKE_CLI_LOG", str(tmp_path / "cli-log.jsonl"))
    monkeypatch.setenv("FAKE_CODEX_EDITS", json.dumps({"src/pkg/model.py": "def reward(x):\n    return x\n"}))
    env = {**gateway_env(tmp_path), "CORALFISH_CODEX_BIN": fake_bin(tmp_path, "codex", "fake_codex.py")}
    head = git(repo_dir, "rev-parse", "HEAD")
    async with Harness(tmp_path / "data", **env) as h:
        assert (await h.post("/api/gateway/codex_cli/probe")).json()["result"]["ok"]
        await h.post("/api/gateway/codex_cli/extra-usage", {"acknowledged": True})
        pid = (await open_folder(h, repo_dir))["id"]
        for a in await h.get(f"/api/projects/{pid}/agents"):
            await h.client.patch(f"/api/projects/{pid}/agents/{a['id']}", json={"cli": "codex_cli"})
        r = await h.client.patch(f"/api/projects/{pid}", json={"mode": "subscription", "repo_python": sys.executable})
        assert r.status_code == 200, r.text
        scripted_plan(h, coding_plan())
        r = await h.post(f"/api/projects/{pid}/messages", {"content": "Fix the reward sign.", "mode": "goal"}, 201)
        await h.idle()
        wid = r.json()["workflow"]["id"]
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf
        with h.ctx.tx() as s:
            code = s.scalars(select(Task).where(Task.workflow_id == wid)).one().output_data["code"]
        assert code["stage"] and code["applied"] == ["src/pkg/model.py"] and code["conflicts"] == []
        assert Path(code["worktree"]).is_relative_to(h.ctx.settings.data_dir / "stages")
        # The change is in the owner's folder; nothing was committed or branched there.
        assert (repo_dir / "src" / "pkg" / "model.py").read_text() == "def reward(x):\n    return x\n"
        assert git(repo_dir, "rev-parse", "HEAD") == head
        assert "coralfish/" not in git(repo_dir, "branch", "--list")
        [branch] = await h.get(f"/api/projects/{pid}/branches")
        assert branch["in_place"] and branch["applied"] == ["src/pkg/model.py"]
        diff = await h.get(f"/api/projects/{pid}/tasks/{branch['task_id']}/diff")
        assert "+    return x" in diff["diff"]


# ---- platform records stay out of the owner's files -----------------------------------------------
def test_records_go_under_coralfish_in_place(tmp_path: Path, plain_dir: Path):
    own = Workspace(tmp_path / "own")
    own.ensure()
    assert own.write_record("reports", "r.md", "x") == "reports/r.md"
    ws = Workspace(plain_dir, in_place=True)
    assert ws.write_record("reports", "r.md", "x") == ".coralfish/reports/r.md"
    assert ws.write_record("decisions", "d.md", "y") == ".coralfish/decisions/d.md"
    assert ws.read_text(".coralfish/reports/r.md")[0] == "x"
    with pytest.raises(WorkspaceError):
        ws.write_record("../x", "r.md", "x")
    with pytest.raises(WorkspaceError):  # agents still cannot write there
        ws.write_text(".coralfish/reports/r.md", "forged", overwrite=True)


async def test_a_workflow_in_place_keeps_reports_and_decisions_in_coralfish(h: Harness, plain_dir: Path):
    from conftest import pending, start_goal

    pid = (await open_folder(h, plain_dir))["id"]
    wid = await start_goal(h, pid)
    for _ in range(5):
        gates = await pending(h, pid)
        if not gates:
            break
        for g in gates:
            await h.post(f"/api/projects/{pid}/approvals/{g['id']}/decision", {"decision": "approve"}, 200)
        await h.idle()
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "completed", wf
    assert wf["report_path"].startswith(".coralfish/reports/")
    assert any((plain_dir / ".coralfish" / "decisions").iterdir())
    assert not (plain_dir / "reports").exists() and not (plain_dir / "decisions").exists()
    files = {f["path"] for f in await h.get(f"/api/projects/{pid}/files")}
    content = await h.get(f"/api/projects/{pid}/files/content?path={wf['report_path']}")
    assert content and not any(f.startswith(".coralfish") for f in files)
