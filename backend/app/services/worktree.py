"""Git worktrees for coding tasks (ADR 0008, step 3).

Coralfish creates one worktree per coding task, on a new branch from the attached repository's
`HEAD`, under its own data folder. The owner's working copy and branches are never touched; only the
repository's `.git` gains the worktree entry and the branch, which `git worktree remove` and
`git branch -D` undo.

After the coding CLI exits, `check_and_commit` inspects the worktree from outside the sandbox and
does not trust it: a change outside the task's write permission, a symbolic link, anything under
`.git` or a file over the size limit is discarded and reported; the rest is committed on the task
branch. Git runs with an argv list, without the user's global or system config, and with hooks
disabled, so nothing the agent wrote is ever executed outside the sandbox.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 2_000_000
DIFF_CHARS = 20_000
IDENTITY = ("Coralfish", "coralfish@localhost")
BRANCH_PREFIX = "coralfish/"
# Legacy branch prefix before the rename to Coralfish; `remove` still accepts it.
LEGACY_BRANCH_PREFIX = "researchos/"


class WorktreeError(Exception):
    pass


def _env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "LANG": "C",
    }


def git(cwd: Path | str, *args: str, check: bool = True) -> str:
    argv = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", f"user.name={IDENTITY[0]}"]
    argv += ["-c", f"user.email={IDENTITY[1]}", *args]
    try:
        out = subprocess.run(argv, cwd=cwd, env=_env(), capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        raise WorktreeError(f"git {args[0]} failed: {e}") from e
    if check and out.returncode != 0:
        raise WorktreeError(f"git {' '.join(args[:2])} failed: {out.stderr.decode(errors='replace').strip()[:500]}")
    return out.stdout.decode("utf-8", errors="replace")


def branch_name(workflow_id: str, task_key: str) -> str:
    return BRANCH_PREFIX + re.sub(r"[^a-z0-9_-]+", "-", f"{workflow_id}-{task_key}".lower()).strip("-")


def create(repo_root: Path, base_dir: Path, branch: str) -> dict[str, str]:
    """A worktree on a new branch from HEAD; reused when it already exists (a resumed task)."""
    path = base_dir / branch.split("/", 1)[1]
    if (path / ".git").exists():
        base = git(path, "merge-base", "HEAD", git(repo_root, "rev-parse", "HEAD").strip()).strip()
        return {"worktree": str(path), "branch": branch, "base": base}
    if path.exists():
        shutil.rmtree(path)  # a half-created worktree from an interrupted run
    base_dir.mkdir(parents=True, exist_ok=True)
    base = git(repo_root, "rev-parse", "HEAD").strip()
    git(repo_root, "worktree", "add", "--quiet", "-b", branch, str(path), base)
    return {"worktree": str(path), "branch": branch, "base": base}


def create_detached(repo_root: Path, base_dir: Path, name: str) -> dict[str, Any]:
    """A worktree at HEAD without a branch, for experiments on the committed code. Reused when it
    exists. Jobs only read it, so it never needs a commit."""
    path = base_dir / re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")
    if (path / ".git").exists():
        return {"worktree": str(path), "branch": None, "base": git(path, "rev-parse", "HEAD").strip()}
    if path.exists():
        shutil.rmtree(path)
    base_dir.mkdir(parents=True, exist_ok=True)
    base = git(repo_root, "rev-parse", "HEAD").strip()
    git(repo_root, "worktree", "add", "--quiet", "--detach", str(path), base)
    return {"worktree": str(path), "branch": None, "base": base}


def _status(wt: Path) -> list[tuple[str, str]]:
    """(status, path) for every change, including untracked files; a rename yields both paths."""
    raw = git(wt, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    parts = raw.split("\0")
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if not entry:
            continue
        status, path = entry[:2], entry[3:]
        out.append((status, path))
        if status[0] in "RC" and i < len(parts):  # the source path follows a rename or copy
            out.append(("D ", parts[i]))
            i += 1
    return out


def _discard(wt: Path, status: str, path: str) -> None:
    full = wt / path
    if status == "??":
        if full.is_symlink() or full.is_file():
            full.unlink(missing_ok=True)
        elif full.is_dir():
            shutil.rmtree(full, ignore_errors=True)
    else:
        git(wt, "restore", "--source=HEAD", "--staged", "--worktree", "--", path, check=False)


def check_and_commit(wt: Path, allow: Callable[[str], bool] | None, message: str) -> dict[str, Any]:
    """Keep the allowed changes (committed on the task branch), discard and report the rest."""
    accepted: list[str] = []
    rejected: list[dict[str, str]] = []
    for status, path in _status(wt):
        full = wt / path
        reason = None
        if path == ".git" or path.startswith(".git/") or "/.git/" in f"/{path}":
            reason = "changes under .git are never allowed"
        elif full.is_symlink():
            reason = "symbolic links are not allowed"
        elif full.is_file() and full.stat().st_size > MAX_FILE_BYTES:
            reason = f"larger than {MAX_FILE_BYTES:,} bytes"
        elif allow is None or not allow(path):
            reason = "outside the task's write permission"
        if reason:
            rejected.append({"path": path, "reason": reason})
            _discard(wt, status, path)
        elif path not in accepted:
            accepted.append(path)
    commit = None
    if accepted:
        git(wt, "add", "--all", "--", *accepted)
        git(wt, "commit", "--quiet", "--no-verify", "-m", message)
        commit = git(wt, "rev-parse", "HEAD").strip()
    return {"commit": commit, "files": accepted, "rejected": rejected}


def remove(repo_root: Path, wt: Path, branch: str | None) -> list[str]:
    """Remove a Coralfish worktree and its `coralfish/` (or legacy `researchos/`) branch from the
    repository. Returns what was removed. Never touches any other branch."""
    done = []
    if branch is not None and not branch.startswith((BRANCH_PREFIX, LEGACY_BRANCH_PREFIX)):
        raise WorktreeError(f"Refusing to delete '{branch}': only {BRANCH_PREFIX} branches are removed.")
    if wt.exists():
        git(repo_root, "worktree", "remove", "--force", str(wt))
        done.append(f"worktree {wt}")
    git(repo_root, "worktree", "prune", check=False)
    if branch and git(repo_root, "branch", "--list", branch).strip():
        git(repo_root, "branch", "-D", branch)
        done.append(f"branch {branch}")
    shutil.rmtree(str(wt) + ".tmp", ignore_errors=True)
    return done


def diff(wt: Path | str, base: str, max_chars: int = DIFF_CHARS) -> tuple[str, str]:
    """(diffstat, diff text capped at max_chars) of the task branch against its base."""
    stat = git(wt, "diff", "--stat", f"{base}..HEAD").strip()
    text = git(wt, "diff", f"{base}..HEAD")
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n[diff truncated: showing {max_chars:,} of {len(text):,} characters]"
    return stat, text
