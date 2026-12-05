"""Project folders (ADR 0009): placements, layout, confinement, moved folders, old workspaces, reveal."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from conftest import Harness, start_goal

from app.models import Project
from app.services import projects as folders
from app.services.workspace import WORKSPACE_DIRS, WorkspaceError


def git_repo(root: Path) -> Path:
    root.mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src" / "model.py").write_text("x = 1\n")
    env = {"PATH": os.environ["PATH"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com", "HOME": str(root.parent)}
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, env=env)
    subprocess.run(["git", "add", "src"], cwd=root, check=True, env=env)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True, env=env)
    return root.resolve()


@pytest.fixture
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return git_repo(tmp_path_factory.mktemp("repos") / "thesis")


def projects_dir(h: Harness) -> Path:
    return h.ctx.settings.projects_dir


async def create(h: Harness, status: int = 201, **body):
    r = await h.post("/api/projects", {"name": "Battery wear study", **body}, status)
    return r.json()


# ---- slugs and targets --------------------------------------------------------------------------
def test_slug_rules(tmp_path: Path):
    assert folders.slugify("Battery wear study") == "battery-wear-study"
    assert folders.slugify("  Café -- Déjà vu!  ") == "cafe-deja-vu"
    assert folders.slugify("电池老化研究").startswith("project-")
    assert len(folders.slugify("x" * 200)) == 60
    for bad in ("Bad", "a_b", "-a", "a-", "a--b", "a" * 61, ""):
        with pytest.raises(folders.ProjectFolderError):
            folders.check_slug(bad)
    (tmp_path / "study").mkdir()
    (tmp_path / "study-2").mkdir()
    assert folders.free_slug(tmp_path, "study") == "study-3"


def test_refused_targets(tmp_path: Path, repo: Path):
    data = tmp_path / "data"
    data.mkdir()
    for target in (data / "p", Path.home(), tmp_path / ".git" / "p", folders.REPO_ROOT / "p"):
        with pytest.raises(folders.ProjectFolderError):
            folders.check_target(target, data_dir=data)
    full = tmp_path / "full"
    full.mkdir()
    (full / "x").write_text("x")
    with pytest.raises(folders.ProjectFolderError) as e:
        folders.check_target(full, data_dir=data)
    assert e.value.status == 409
    (tmp_path / "empty").mkdir()
    assert folders.check_target(tmp_path / "empty", data_dir=data) == (tmp_path / "empty").resolve()
    with pytest.raises(folders.ProjectFolderError):  # repo placement: only below research/
        folders.check_target(repo / "src" / "p", data_dir=data, repo_root=repo)


# ---- own placement ------------------------------------------------------------------------------
async def test_own_folder_layout(h: Harness):
    p = await create(h, description="How fast batteries wear.")
    folder = projects_dir(h) / "battery-wear-study"
    shown = p["folder"].pop("display")
    assert shown.endswith("/battery-wear-study")
    assert p["folder"] == {
        "path": str(folder.resolve()),
        "placement": "own",
        "slug": "battery-wear-study",
        "legacy": False,
        "exists": True,
    }
    for d in WORKSPACE_DIRS:
        assert (folder / d).is_dir()
    assert not (folder / "code").exists()
    assert "How fast batteries wear." in (folder / "README.md").read_text()
    assert json.loads((folder / ".coralfish" / "project.json").read_text())["id"] == p["id"]
    assert json.loads((folder / "canvas.json").read_text()) == folders.empty_canvas("Battery wear study")
    again = await create(h)
    assert again["folder"]["slug"] == "battery-wear-study-2"


async def test_given_slug(h: Harness):
    assert (await create(h, slug="ev-study"))["folder"]["slug"] == "ev-study"
    await create(h, 409, slug="ev-study")  # exists and is not empty
    await create(h, 400, slug="EV Study")
    (projects_dir(h) / "empty-one").mkdir()
    assert (await create(h, slug="empty-one"))["folder"]["slug"] == "empty-one"


async def test_readme_follows_renames_until_the_human_edits_it(h: Harness):
    p = await create(h)
    readme = Path(p["folder"]["path"]) / "README.md"
    r = await h.client.patch(f"/api/projects/{p['id']}", json={"name": "Battery ageing"})
    assert r.status_code == 200
    assert readme.read_text().startswith("# Battery ageing")
    readme.write_text("# My own notes\n")
    await h.client.patch(f"/api/projects/{p['id']}", json={"name": "Something else"})
    assert readme.read_text() == "# My own notes\n"


# ---- confinement --------------------------------------------------------------------------------
async def test_reserved_files_cannot_be_written_or_deleted(h: Harness):
    p = await create(h)
    ws = h.ctx.workspace(p["id"])
    for rel in (
        "canvas.json",
        "Canvas.JSON",
        ".coralfish/project.json",
        ".Coralfish/x",
        ".researchos/project.json",
        ".ResearchOS/x",
    ):
        with pytest.raises(WorkspaceError) as e:
            ws.write_text(rel, "{}", overwrite=True)
        assert e.value.status == 403
    with pytest.raises(WorkspaceError):
        ws.delete("canvas.json")
    for folder in (".", "./", ".coralfish", ".researchos"):  # an empty folder means context/, where any name is fine
        r = await h.client.post(
            f"/api/projects/{p['id']}/files",
            files={"file": ("canvas.json", b"{}")},
            data={"folder": folder, "overwrite": "true"},
        )
        assert r.status_code in (400, 403), r.text
    assert ws.write_text("notes/a.md", "ok") == "notes/a.md"


# ---- repo placement -----------------------------------------------------------------------------
async def test_repo_placement(h: Harness, repo: Path):
    p = await create(h, placement="repo", repo_path=str(repo))
    folder = repo / "research" / "battery-wear-study"
    assert p["folder"]["placement"] == "repo" and p["folder"]["path"] == str(folder)
    assert p["repo_path"] == str(repo)
    assert (folder / "README.md").is_file()
    agents = await h.get(f"/api/projects/{p['id']}/agents")
    assert all("repo.read_file" in a["tools"] for a in agents)
    ws = h.ctx.workspace(p["id"])
    assert ws.write_text("notes/n.md", "x") == "notes/n.md"
    for rel in ("../../src/model.py", "../x", "/etc/passwd"):
        with pytest.raises(WorkspaceError):
            ws.write_text(rel, "x", overwrite=True)
    assert (repo / "src" / "model.py").read_text() == "x = 1\n"
    # The project lives in that repository, so it cannot be detached or swapped.
    r = await h.client.patch(f"/api/projects/{p['id']}", json={"repo_path": ""})
    assert r.status_code == 400
    await create(h, 400, placement="repo")  # no repository given


async def test_repo_placement_refuses_a_symlinked_research_folder(h: Harness, repo: Path, tmp_path: Path):
    elsewhere = tmp_path.parent / f"{tmp_path.name}-elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, repo / "research")
    await create(h, 403, placement="repo", repo_path=str(repo))
    assert not any(elsewhere.iterdir())


async def test_a_symlink_planted_later_is_refused(h: Harness, repo: Path, tmp_path: Path):
    p = await create(h, placement="repo", repo_path=str(repo))
    folder = repo / "research" / "battery-wear-study"
    elsewhere = tmp_path.parent / f"{tmp_path.name}-planted"
    folder.rename(elsewhere)
    os.symlink(elsewhere, folder)
    h.ctx.forget_folder(p["id"])
    r = await h.client.get(f"/api/projects/{p['id']}/files")
    assert r.status_code == 409


# ---- moved or missing folders -------------------------------------------------------------------
async def test_missing_folder_is_reported_and_can_be_relinked(h: Harness, tmp_path: Path):
    p = await create(h)
    folder = Path(p["folder"]["path"])
    moved = projects_dir(h) / "moved-here"
    folder.rename(moved)
    r = await h.client.get(f"/api/projects/{p['id']}/files")
    assert r.status_code == 409 and "missing" in r.json()["detail"]
    assert not folder.exists()  # never recreated silently
    assert (await h.get(f"/api/projects/{p['id']}"))["folder"]["exists"] is False

    other = await create(h)
    wrong = await h.post(f"/api/projects/{p['id']}/folder/relink", {"path": other["folder"]["path"]})
    assert wrong.status_code == 409
    ok = await h.post(f"/api/projects/{p['id']}/folder/relink", {"path": str(moved)})
    assert ok.status_code == 200, ok.text
    assert ok.json()["folder"]["path"] == str(moved.resolve())
    assert (await h.client.get(f"/api/projects/{p['id']}/files")).status_code == 200


# ---- projects from before ADR 0009 --------------------------------------------------------------
def make_legacy(h: Harness, pid: str) -> Path:
    with h.ctx.tx() as s:
        p = s.get(Project, pid)
        p.folder_path, p.slug = None, None
    h.ctx.forget_folder(pid)
    old = h.ctx.settings.workspaces_dir / pid
    (old / "reports").mkdir(parents=True)
    (old / "reports" / "r.md").write_text("old report\n")
    return old


async def test_old_workspace_keeps_working_then_is_copied(h: Harness):
    p = await create(h)
    old = make_legacy(h, p["id"])
    info = (await h.get(f"/api/projects/{p['id']}"))["folder"]
    assert info["legacy"] is True and info["path"] == str(old)
    assert "reports/r.md" in [f["path"] for f in await h.get(f"/api/projects/{p['id']}/files")]
    orphan = h.ctx.settings.workspaces_dir / "prj_0123456789ab"
    orphan.mkdir()
    states = {e["name"]: e["state"] for e in await h.get("/api/legacy-workspaces")}
    assert states[p["id"]] == "in_use" and states[orphan.name] == "orphan"
    r = await h.client.delete(f"/api/legacy-workspaces/{p['id']}", params={"confirm": p["id"]})
    assert r.status_code == 409  # still in use

    moved = await h.post(f"/api/projects/{p['id']}/folder/move", {"slug": "old-study"})
    assert moved.status_code == 200, moved.text
    new = projects_dir(h) / "old-study"
    assert (new / "reports" / "r.md").read_text() == "old report\n"
    assert json.loads((new / ".coralfish" / "project.json").read_text())["id"] == p["id"]
    assert old.is_dir()  # copied, not moved
    assert {e["name"]: e["state"] for e in await h.get("/api/legacy-workspaces")}[p["id"]] == "moved"
    await h.post(f"/api/projects/{p['id']}/folder/move", {}, 409)  # already has a folder

    assert (await h.client.delete(f"/api/legacy-workspaces/{p['id']}")).status_code == 400  # no confirmation
    for name in (p["id"], orphan.name):
        r = await h.client.delete(f"/api/legacy-workspaces/{name}", params={"confirm": name})
        assert r.status_code == 204
    assert not old.exists() and not orphan.exists()
    assert (await h.client.delete("/api/legacy-workspaces/..", params={"confirm": ".."})).status_code in (404, 405)


async def test_move_waits_for_open_workflows(h: Harness):
    pid = await h.project_id()
    make_legacy(h, pid)
    await start_goal(h, pid)  # stops at the plan approval
    await h.post(f"/api/projects/{pid}/folder/move", {}, 409)


# ---- reveal -------------------------------------------------------------------------------------
async def test_reveal_uses_the_stored_path(h: Harness, monkeypatch: pytest.MonkeyPatch):
    calls: list[list[str]] = []

    def fake_run(argv):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0 if argv[1] == "-R" else 1)

    monkeypatch.setattr(folders, "_run", fake_run)
    monkeypatch.setattr(folders.sys, "platform", "darwin")
    p = await create(h)
    r = await h.post(f"/api/projects/{p['id']}/folder/reveal", {"target": "finder", "path": "/etc"})
    assert r.status_code == 204
    assert calls == [["open", "-R", p["folder"]["path"]]]
    r = await h.post(f"/api/projects/{p['id']}/folder/reveal", {"target": "vscode"})
    assert r.status_code == 409 and "VS Code" in r.json()["detail"]
    assert calls[1] == ["open", "-a", "Visual Studio Code", p["folder"]["path"]]
    await h.post(f"/api/projects/{p['id']}/folder/reveal", {"target": "terminal"}, 422)


# ---- Projects home ------------------------------------------------------------------------------
async def test_overview_reports_what_needs_the_human_and_the_canvas_outline(h: Harness):
    demo = await h.project_id()
    await start_goal(h, demo)  # stops at the plan approval
    p = await create(h)
    folder = Path(p["folder"]["path"])
    canvas = folders.empty_canvas("x") | {
        "cards": {
            "c1": {"board": "root", "kind": "goal", "x": 10, "y": 20, "w": 300, "h": 100, "ref": "secret"},
            "c2": {"board": "b_sub", "kind": "note", "x": 0, "y": 0, "w": 10, "h": 10},
            "c3": {"kind": "note", "x": "bad", "y": 0, "w": 10, "h": 10},
        }
    }
    (folder / "canvas.json").write_text(json.dumps(canvas))
    rows = {r["id"]: r for r in await h.get("/api/projects/overview")}
    assert rows[demo]["needs_you"] >= 1
    assert isinstance(rows[demo]["needs_agent_position"], int)
    assert rows[demo]["workflow"]["status"] == "waiting_approval"
    assert rows[p["id"]]["needs_you"] == 0 and rows[p["id"]]["workflow"] is None
    # Layout only: positions and kinds of root cards, never refs or content.
    assert rows[p["id"]]["canvas"] == [{"x": 10, "y": 20, "w": 300, "h": 100, "kind": "goal"}]
    (folder / "canvas.json").write_text("{ not json")
    assert {r["id"]: r for r in await h.get("/api/projects/overview")}[p["id"]]["canvas"] == []


async def test_folder_preview_matches_creation_and_creates_nothing(h: Harness, repo: Path):
    first = await h.get("/api/projects/folder-preview?name=Battery%20wear%20study")
    assert first["ok"] and first["slug"] == "battery-wear-study"
    assert first["path"] == str(projects_dir(h) / "battery-wear-study")
    assert not (projects_dir(h) / "battery-wear-study").exists()
    created = await create(h)
    assert created["folder"]["slug"] == first["slug"]
    assert (await h.get("/api/projects/folder-preview?name=Battery%20wear%20study"))["slug"] == "battery-wear-study-2"
    taken = await h.get("/api/projects/folder-preview?slug=battery-wear-study")
    assert not taken["ok"] and "not empty" in taken["error"]
    assert not (await h.get("/api/projects/folder-preview?slug=Bad%20Name"))["ok"]

    in_repo = await h.get(f"/api/projects/folder-preview?name=EV&placement=repo&repo_path={repo}")
    assert in_repo["ok"] and in_repo["path"] == str(repo / "research" / "ev")
    assert not (repo / "research").exists()
    assert not (await h.get("/api/projects/folder-preview?name=EV&placement=repo"))["ok"]
    assert not (await h.get("/api/projects/folder-preview?name=EV&placement=repo&repo_path=/nope"))["ok"]


async def test_settings_tell_where_projects_go_and_the_default_team(h: Harness):
    s = await h.get("/api/settings")
    assert s["projects_dir"] == folders.display_path(projects_dir(h))
    assert [a["role"] for a in s["default_team"]] == ["manager", "researcher", "reviewer"]
