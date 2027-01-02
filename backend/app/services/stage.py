"""In-place coding for a folder project (ADR 0011).

A coding CLI never runs in the owner's folder itself. For each run Coralfish copies the folder into a
private stage under its data folder and makes the copy a git repository with one snapshot commit.
The CLI edits the stage; `worktree.check_and_commit` checks it from outside the sandbox exactly as
for a worktree (scope, symbolic links, `.git`, size) and commits what is allowed. `apply` then
writes those committed changes back into the owner's folder, through `Workspace`, and only where
the folder still holds what the snapshot held: a file the owner changed in the meantime is left
alone and reported as a conflict. Coralfish never runs git in the owner's folder.

What is copied: for a git folder, the files git would list (tracked and untracked, not ignored);
otherwise every file outside `SKIP_DIRS` and hidden folders. Symbolic links, files inside `.git` or
`.coralfish`, and secret-looking files (`repo.denied`) are never copied, so the agent cannot read
them.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import threading
from pathlib import Path
from typing import Any

from app.services import worktree
from app.services.repo import denied
from app.services.workspace import SKIP_DIRS, Workspace, WorkspaceError, confined_resolve

MAX_FILES = 20_000
MAX_BYTES = 500_000_000
# Tasks run in parallel and may write the same file: comparing and writing is one step.
_APPLY = threading.Lock()


class StageError(worktree.WorktreeError):
    pass


def _candidates(folder: Path) -> list[str]:
    if (folder / ".git").is_dir():
        raw = worktree.git(folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        return sorted({r for r in raw.split("\0") if r})
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        d = Path(dirpath)
        dirnames[:] = [n for n in dirnames if not n.startswith(".") and n not in SKIP_DIRS]
        out.extend((d / n).relative_to(folder).as_posix() for n in filenames)
        if len(out) > MAX_FILES:
            break
    return sorted(out)


def source_files(folder: Path) -> list[str]:
    """The folder's files a coding agent may see, relative to the folder."""
    files = []
    for rel in _candidates(folder):
        parts = rel.split("/")
        if parts[0] == ".coralfish" or ".git" in parts or denied(rel):
            continue
        try:
            path, _ = confined_resolve(folder, rel, err_cls=StageError, label="project folder")
        except StageError:
            continue  # a symbolic link along the path
        if path.is_file() and not path.is_symlink():
            files.append(rel)
    if len(files) > MAX_FILES:
        raise StageError(f"The folder has more than {MAX_FILES:,} files; too large to work on in place.")
    return files


def create(folder: Path, stage: Path, branch: str) -> dict[str, Any]:
    """A fresh stage of `folder` at `stage`, committed once as the base."""
    if stage.exists():
        shutil.rmtree(stage)
    shutil.rmtree(str(stage) + ".tmp", ignore_errors=True)
    stage.mkdir(parents=True)
    total = 0
    for rel in source_files(folder):
        src, dst = folder / rel, stage / rel
        total += src.stat().st_size
        if total > MAX_BYTES:
            shutil.rmtree(stage, ignore_errors=True)
            raise StageError(f"The folder holds more than {MAX_BYTES // 1_000_000} MB; too large to work on in place.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=False)
    worktree.git(stage, "init", "--quiet", "--initial-branch", branch.replace("/", "-"))
    worktree.git(stage, "add", "--all", "--force", ".")
    worktree.git(stage, "commit", "--quiet", "--no-verify", "--allow-empty", "-m", f"Snapshot of {folder.name}")
    base = worktree.git(stage, "rev-parse", "HEAD").strip()
    return {"worktree": str(stage), "branch": branch, "base": base, "stage": True, "folder": str(folder)}


def _blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def _base_blob(stage: Path, base: str, rel: str) -> str | None:
    out = worktree.git(stage, "rev-parse", "--quiet", "--verify", f"{base}:{rel}", check=False).strip()
    return out or None


def apply(stage: Path, base: str, files: list[str], ws: Workspace) -> dict[str, Any]:
    """Write the stage's committed changes (`files`, relative paths) into the owner's folder."""
    with _APPLY:
        return _apply(stage, base, files, ws)


def _apply(stage: Path, base: str, files: list[str], ws: Workspace) -> dict[str, Any]:
    applied: list[str] = []
    conflicts: list[dict[str, str]] = []
    for rel in files:
        try:
            target = ws.resolve(rel)
            expected = _base_blob(stage, base, rel)
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise WorkspaceError("not a regular file in your folder")
            current = _blob_id(target.read_bytes()) if target.exists() else None
            if current != expected:
                conflicts.append({"path": rel, "reason": "changed in your folder while the agent worked"})
                continue
            new = stage / rel
            if new.is_file() and not new.is_symlink():
                ws.write_bytes(rel, new.read_bytes(), overwrite=True)
            elif target.exists():
                ws.delete(rel)
            applied.append(rel)
        except (OSError, WorkspaceError) as e:
            conflicts.append({"path": rel, "reason": str(e)})
    return {"applied": applied, "conflicts": conflicts}


def remove(stage: Path) -> list[str]:
    done = []
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
        done.append(f"stage {stage}")
    shutil.rmtree(str(stage) + ".tmp", ignore_errors=True)
    return done
