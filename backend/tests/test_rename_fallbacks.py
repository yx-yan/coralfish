"""Compatibility fallback tests for the rename from ResearchOS to Coralfish."""

from __future__ import annotations

import json
import logging
import sqlite3
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.db import Database, adopt_legacy_db
from app.services import canvas as canvas_service
from app.services import projects as folders
from app.services import worktree
from app.services.workspace import Workspace, WorkspaceError


def test_legacy_env_vars_are_read_with_a_single_warning_and_new_names_win(monkeypatch, caplog, tmp_path):
    monkeypatch.setenv("RESEARCHOS_PORT", "9101")
    monkeypatch.setenv("RESEARCHOS_DATA_DIR", str(tmp_path / "old-data"))
    monkeypatch.setenv("CORALFISH_PORT", "9202")  # new name takes precedence over RESEARCHOS_PORT
    monkeypatch.delenv("CORALFISH_DATA_DIR", raising=False)

    with caplog.at_level(logging.WARNING, logger="coralfish.config"):
        s = Settings(_env_file=None)

    assert s.port == 9202
    assert s.data_dir == tmp_path / "old-data"
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "RESEARCHOS_DATA_DIR" in warnings[0]
    assert "RESEARCHOS_PORT" not in warnings[0]


def test_legacy_database_and_wal_sidecars_are_renamed_before_opening(tmp_path):
    old = tmp_path / "researchos.db"
    conn = sqlite3.connect(old)
    conn.execute("CREATE TABLE keep (v TEXT)")
    conn.execute("INSERT INTO keep VALUES ('ok')")
    conn.commit()
    conn.close()
    Path(f"{old}-wal").write_bytes(b"")
    Path(f"{old}-shm").write_bytes(b"")

    new = tmp_path / "coralfish.db"
    db = Database(new)
    try:
        assert new.exists()
        assert not old.exists()
        assert not Path(f"{old}-wal").exists()
        assert not Path(f"{old}-shm").exists()
        with db.engine.connect() as c:
            assert c.exec_driver_sql("SELECT v FROM keep").scalar() == "ok"
    finally:
        db.dispose()


def test_legacy_database_is_not_overwritten_when_coralfish_db_exists(tmp_path):
    old = tmp_path / "researchos.db"
    new = tmp_path / "coralfish.db"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    assert adopt_legacy_db(new) is False
    assert old.read_bytes() == b"old"
    assert new.read_bytes() == b"new"


def test_legacy_project_marker_is_read_renamed_and_reserved(tmp_path, caplog):
    folder = tmp_path / "study"
    (folder / ".researchos").mkdir(parents=True)
    (folder / ".researchos" / "project.json").write_text(json.dumps({"id": "prj_old"}) + "\n", encoding="utf-8")
    good_canvas = canvas_service.empty("Old study")
    (folder / ".researchos" / "canvas.last.json").write_text(json.dumps(good_canvas) + "\n", encoding="utf-8")
    (folder / "canvas.json").write_text("{broken", encoding="utf-8")

    with caplog.at_level(logging.INFO, logger="coralfish.projects"):
        marker = folders.read_marker(folder)
    assert marker == {"id": "prj_old"}
    assert (folder / ".coralfish" / "project.json").is_file()
    assert not (folder / ".researchos").exists()
    assert any("Renamed legacy project marker folder" in r.getMessage() for r in caplog.records)

    loaded = canvas_service.load(folder, "Old study")
    assert loaded.error is not None
    assert loaded.canvas["boards"]["root"]["title"] == "Old study"

    ws = Workspace(folder)
    for reserved in (".coralfish/project.json", ".researchos/project.json"):
        with pytest.raises(WorkspaceError) as exc:
            ws.write_text(reserved, "nope")
        assert exc.value.status == 403


def test_worktree_remove_accepts_both_coralfish_and_legacy_researchos_branches(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    worktree.git(repo, "add", "README.md")
    worktree.git(repo, "commit", "-q", "-m", "init")

    new_branch = worktree.branch_name("wf1", "t1")
    assert new_branch.startswith("coralfish/")
    legacy_branch = "researchos/wf0-t1"

    wts = tmp_path / "wts"
    wt_new = worktree.create(repo, wts, new_branch)
    wt_old = worktree.create(repo, wts, legacy_branch)

    assert worktree.remove(repo, Path(wt_new["worktree"]), new_branch)
    assert worktree.remove(repo, Path(wt_old["worktree"]), legacy_branch)

    with pytest.raises(worktree.WorktreeError):
        worktree.remove(repo, wts / "nope", "main")
