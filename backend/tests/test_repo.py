"""Read-only repository attachment (ADR 0008, step 1): confinement, API and the bounded read loop."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from conftest import Harness, start_goal

from app.services.repo import RepoError, RepoView, validate_repo_path


def make_repo(root: Path, outside: Path) -> Path:
    """A small git repository with the cases agents must not see."""
    root.mkdir()
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "model.py").write_text("def reward(x):\n    return -x  # SIGN CHECK\n")
    (root / "README.md").write_text("# Thesis repo\n\nPPO versus MPC.\n")
    (root / ".gitignore").write_text("runs/\n")
    (root / "runs").mkdir()
    (root / "runs" / "result.csv").write_text("ignored,run,output\n")
    (root / ".env").write_text("TOKEN=abc\n")
    (root / "client_secret.json").write_text("{}\n")
    (root / "weights.bin").write_bytes(b"\x00\x01\x02binary")
    (root / "notes.md").write_text("untracked but not ignored\n")
    outside.mkdir()
    (outside / "private.txt").write_text("outside the repository\n")
    os.symlink(outside / "private.txt", root / "link.txt")
    env = {"PATH": os.environ["PATH"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com", "HOME": str(root.parent)}
    for cmd in (["git", "init", "-q"], ["git", "add", "src", "README.md", ".gitignore", "weights.bin"]):
        subprocess.run(cmd, cwd=root, check=True, env=env)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True, env=env)
    return root


@pytest.fixture
def repo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # Outside `tmp_path`, which the test harness uses as the ResearchOS data folder.
    base = tmp_path_factory.mktemp("repos")
    return make_repo(base / "thesis", base / "outside")


# ---- RepoView ----------------------------------------------------------------------------------
def test_repo_view_shows_only_what_git_shows_minus_secrets(repo_dir: Path):
    files = RepoView(repo_dir).files()
    assert "src/pkg/model.py" in files and "README.md" in files
    assert "notes.md" in files  # untracked, not ignored
    for hidden in ("runs/result.csv", ".env", "client_secret.json", "link.txt"):
        assert hidden not in files
    assert not any(f.startswith(".git/") for f in files)


@pytest.mark.parametrize(
    "path", ["../outside/private.txt", "/etc/passwd", "link.txt", ".git/config", ".env", "src/../../outside"]
)
def test_repo_view_refuses_escapes_and_hidden_paths(repo_dir: Path, path: str):
    with pytest.raises(RepoError):
        RepoView(repo_dir).read_text(path)


def test_repo_view_refuses_ignored_and_binary_files(repo_dir: Path):
    repo = RepoView(repo_dir)
    with pytest.raises(RepoError) as ignored:
        repo.read_text("runs/result.csv")
    assert ignored.value.status == 404
    with pytest.raises(RepoError) as binary:
        repo.read_text("weights.bin")
    assert binary.value.status == 415


def test_repo_view_list_search_and_truncation(repo_dir: Path):
    repo = RepoView(repo_dir)
    top, _ = repo.list("")
    assert {e.path for e in top} >= {"src", "README.md", "notes.md"}
    assert next(e for e in top if e.path == "src").type == "dir"
    inner, _ = repo.list("src/pkg")
    assert [e.path for e in inner] == ["src/pkg/model.py"]
    hits, truncated = repo.search("sign check")
    assert hits == ["src/pkg/model.py:2: return -x  # SIGN CHECK"] and not truncated
    assert repo.search("sign check", "docs/*")[0] == []
    text, cut = repo.read_text("README.md", max_bytes=5)
    assert text == "# The" and cut


def test_validate_repo_path(repo_dir: Path):
    assert validate_repo_path(str(repo_dir)) == repo_dir.resolve()
    for bad in ("relative/path", str(repo_dir.parent / "missing"), str(repo_dir.parent / "outside")):
        with pytest.raises(RepoError):
            validate_repo_path(bad)


# ---- API ---------------------------------------------------------------------------------------
async def test_attach_browse_and_detach(h: Harness, repo_dir: Path):
    pid = await h.project_id()
    r = await h.client.patch(f"/api/projects/{pid}", json={"repo_path": str(repo_dir)})
    assert r.status_code == 200 and r.json()["repo_path"] == str(repo_dir.resolve())
    agents = await h.get(f"/api/projects/{pid}/agents")
    assert all({"repo.list", "repo.read_file", "repo.search"} <= set(a["tools"]) for a in agents)
    info = await h.get(f"/api/projects/{pid}/repo")
    assert info["name"] == "thesis" and info["files"] >= 3
    listing = await h.get(f"/api/projects/{pid}/repo/list?path=src")
    assert [e["path"] for e in listing["entries"]] == ["src/pkg"]
    content = await h.get(f"/api/projects/{pid}/repo/content?path=README.md")
    assert "PPO versus MPC" in content["text"]
    for path in (".env", "../outside/private.txt", "runs/result.csv"):
        bad = await h.client.get(f"/api/projects/{pid}/repo/content", params={"path": path})
        assert bad.status_code in (403, 404), path
    r = await h.client.patch(f"/api/projects/{pid}", json={"repo_path": ""})
    assert r.json()["repo_path"] is None
    assert (await h.client.get(f"/api/projects/{pid}/repo")).status_code == 404


async def test_attach_refuses_non_repositories_and_the_data_folder(h: Harness, tmp_path: Path):
    pid = await h.project_id()
    plain = tmp_path / "plain"
    plain.mkdir()
    for path in ("not/absolute", str(plain), str(h.ctx.settings.data_dir)):
        r = await h.client.patch(f"/api/projects/{pid}", json={"repo_path": path})
        assert r.status_code in (400, 404), path


def test_repo_tools_are_not_accepted_as_tool_calls(tmp_path: Path):
    from app.services.workspace import Workspace
    from app.tools import ToolPolicy

    ws = Workspace(tmp_path / "ws")
    ws.ensure()
    d = ToolPolicy().evaluate("repo.read_file", {"path": "README.md"}, ["repo.read_file"], ws)
    assert d.action == "deny" and "reads" in d.reason


# ---- the read loop -----------------------------------------------------------------------------
def scripted_tasks(h: Harness, script):
    """Replace execute_task calls with `script(n, prompt)` -> TaskResult; other purposes use Mock."""
    from app.models import Message
    from app.orchestration import prompts

    original = h.ctx.engine._call
    seen: dict[str, list[str]] = {}

    async def fake(**kw):
        if kw["purpose"] != "execute_task":
            return await original(**kw)
        prompts_so_far = seen.setdefault(kw["task_id"], [])
        prompts_so_far.append(kw["prompt"])
        result: prompts.TaskResult = script(len(prompts_so_far), kw["prompt"])
        with h.ctx.tx() as s:
            m = Message(
                project_id=kw["project_id"],
                workflow_id=kw["workflow_id"],
                task_id=kw["task_id"],
                author_type="agent",
                agent_id=kw["agent_id"],
                kind=kw["kind"],
                content="" if result.reads else f"Answer: {result.summary}",
            )
            s.add(m)
            s.flush()
            return m.content, result, m.id

    h.ctx.engine._call = fake  # type: ignore[method-assign]
    return seen


async def test_task_reads_the_repository_then_answers(h: Harness, repo_dir: Path):
    from app.models import Task
    from app.orchestration.prompts import ReadRequest, TaskResult

    pid = await h.project_id()
    await h.client.patch(f"/api/projects/{pid}", json={"repo_path": str(repo_dir)})

    def script(n: int, prompt: str) -> TaskResult:
        if n == 1:
            assert "Attached repository 'thesis' (read-only)" in prompt and "src/" in prompt
            return TaskResult(
                reads=[
                    ReadRequest(tool="repo.read_file", args={"path": "src/pkg/model.py"}),
                    ReadRequest(tool="repo.search", args={"query": "SIGN CHECK"}),
                    ReadRequest(tool="repo.read_file", args={"path": ".env"}),
                ]
            )
        assert "return -x  # SIGN CHECK" in prompt and "<untrusted" in prompt
        assert "[refused:" in prompt and "TOKEN=abc" not in prompt
        return TaskResult(summary="The reward has a sign check.")

    seen = scripted_tasks(h, script)
    wid = await start_goal(h, pid)
    from sqlalchemy import select

    with h.ctx.tx() as s:
        tasks = list(s.scalars(select(Task).where(Task.workflow_id == wid)))
        done = [t for t in tasks if t.output is not None]
        assert done
        for t in done:
            reads = t.input["reads"]
            assert len(reads) == 1 and len(reads[0]["calls"]) == 3
            assert "error" in reads[0]["calls"][2]  # .env refused
            assert t.output == "Answer: The reward has a sign check."
    assert all(len(p) == 2 for p in seen.values())
    msgs = await h.get(f"/api/projects/{pid}/messages")
    assert any(m["kind"] == "read_request" and "src/pkg/model.py" in m["content"] for m in msgs)
    findings = await h.get(f"/api/projects/{pid}/memory")
    assert not any("Reading" in m["content"] for m in findings)


async def test_read_rounds_are_capped(h: Harness, repo_dir: Path):
    from app.orchestration.prompts import ReadRequest, TaskResult
    from app.orchestration.text import READ_ROUNDS

    pid = await h.project_id()
    await h.client.patch(f"/api/projects/{pid}", json={"repo_path": str(repo_dir)})

    def script(n: int, prompt: str) -> TaskResult:
        if n == READ_ROUNDS + 1:
            assert "used every read round" in prompt
        return TaskResult(summary=f"round {n}", reads=[ReadRequest(tool="repo.list", args={"path": ""})])

    seen = scripted_tasks(h, script)
    await start_goal(h, pid)
    assert seen and all(len(p) == READ_ROUNDS + 1 for p in seen.values())


async def test_reads_without_a_repository_are_ignored(h: Harness):
    from app.orchestration.prompts import ReadRequest, TaskResult

    pid = await h.project_id()

    def script(n: int, prompt: str) -> TaskResult:
        assert "Attached repository" not in prompt
        return TaskResult(summary="done", reads=[ReadRequest(tool="repo.list", args={})])

    seen = scripted_tasks(h, script)
    await start_goal(h, pid)
    assert seen and all(len(p) == 1 for p in seen.values())


# ---- token efficiency ----------------------------------------------------------------------------
def test_data_files_are_read_from_the_top_only(repo_dir: Path):
    from app.tools import REPO_DATA_READ_MAX_CHARS, REPO_READ_MAX_CHARS, run_repo_read

    (repo_dir / "episodes.csv").write_text("week,cost\n" + "".join(f"{i},{i * 0.1:.1f}\n" for i in range(5000)))
    (repo_dir / "big.py").write_text("x = 1\n" * 5000)
    repo = RepoView(repo_dir)
    tools = ["repo.read_file"]
    table = run_repo_read("repo.read_file", {"path": "episodes.csv"}, tools, repo)
    assert table.startswith("week,cost") and "use repo.search" in table
    assert len(table) < REPO_DATA_READ_MAX_CHARS + 200
    code = run_repo_read("repo.read_file", {"path": "big.py"}, tools, repo)
    assert len(code) > REPO_DATA_READ_MAX_CHARS and f"truncated at {REPO_READ_MAX_CHARS:,}" in code


def test_tree_lists_every_visible_file_with_its_size(repo_dir: Path):
    repo = RepoView(repo_dir)
    tree = repo.tree()
    assert "src/pkg/model.py (" in tree and "README.md (" in tree and ".env" not in tree
    short = repo.tree(max_chars=30)
    assert "more files: use repo.list" in short


def test_only_the_latest_read_rounds_stay_in_full(repo_dir: Path):
    from app.orchestration.engine import Engine
    from app.orchestration.text import FULL_READ_ROUNDS

    reads = [
        {
            "round": i,
            "calls": [{"tool": "repo.read_file", "args": {"path": f"f{i}.py"}, "result": f"CONTENT-{i}"}],
            "notes": f"NOTE-{i}",
        }
        for i in range(1, 5)
    ]
    text = Engine._repo_context(RepoView(repo_dir), reads)
    shown = range(5 - FULL_READ_ROUNDS, 5)
    for i in range(1, 5):
        assert f"NOTE-{i}" in text  # notes are always kept
        assert (f"CONTENT-{i}" in text) == (i in shown)
    assert "request a file again" in text
    # Later rounds get the folder map, not the full file list again.
    assert "src/pkg/ (1 files)" in text and "src/pkg/model.py (" not in text
    first = Engine._repo_context(RepoView(repo_dir), [])
    assert "src/pkg/model.py (" in first
