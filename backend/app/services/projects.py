"""Project folders (ADR 0009).

A project's files live in a readable folder: `<projects dir>/<slug>/` ("own" placement) or
`<repo>/research/<slug>/` inside an attached repository ("repo" placement). Projects created before
ADR 0009 keep their files in `<data dir>/workspaces/<id>/` until the human copies them to a folder.

Everything here works on paths Coralfish chose or a human gave through the API; agents never reach
this module. File access by agents still goes through `Workspace.resolve`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from app.config import REPO_ROOT
from app.services.workspace import WORKSPACE_DIRS

log = logging.getLogger("coralfish.projects")

SLUG_MAX = 60
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_LEGACY_RE = re.compile(r"prj_[0-9a-f]{6,32}")
MARKER_DIR = ".coralfish"
# Legacy project marker folder before the rename to Coralfish.
LEGACY_MARKER_DIR = ".researchos"
MARKER = f"{MARKER_DIR}/project.json"
LEGACY_MARKER = f"{LEGACY_MARKER_DIR}/project.json"
CANVAS = "canvas.json"
README = "README.md"


def adopt_marker_dir(folder: Path) -> bool:
    """Rename a legacy `.researchos/` marker folder to `.coralfish/` on first use."""
    old = folder / LEGACY_MARKER_DIR
    new = folder / MARKER_DIR
    if not old.is_dir() or old.is_symlink() or new.exists():
        return False
    try:
        os.rename(old, new)
    except OSError as e:
        log.warning("Could not rename legacy marker folder %s to %s: %s", old, new, e)
        return False
    log.info("Renamed legacy project marker folder %s to %s", old, new)
    return True


class ProjectFolderError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---- slugs ------------------------------------------------------------------------------------
def slugify(name: str) -> str:
    """Lowercase ASCII letters, digits and single hyphens, at most 60 characters. A name with no
    usable characters (for example a Chinese name) gives `project-<6 hex>`."""
    ascii_ = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-")[:SLUG_MAX].strip("-")
    return slug or f"project-{secrets.token_hex(3)}"


def check_slug(slug: str) -> str:
    if not isinstance(slug, str) or len(slug) > SLUG_MAX or not _SLUG_RE.fullmatch(slug):
        raise ProjectFolderError(
            "The folder name may use lowercase letters, digits and single hyphens (at most 60 characters)."
        )
    return slug


def free_slug(parent: Path, base: str) -> str:
    """`base`, or `base-2`, `base-3`… for the first name that does not exist in `parent`."""
    if not (parent / base).exists():
        return base
    for n in range(2, 1000):
        suffix = f"-{n}"
        cand = base[: SLUG_MAX - len(suffix)].rstrip("-") + suffix
        if not (parent / cand).exists():
            return cand
    raise ProjectFolderError("Could not find a free folder name.", 409)


# ---- where a folder may be --------------------------------------------------------------------
def check_target(target: Path, *, data_dir: Path, repo_root: Path | None = None) -> Path:
    """Refuse folders a project must not use. Checks run on the path with symlinks resolved.

    - inside a `.git` folder, inside the Coralfish checkout or its data folder, or the home folder;
    - an existing folder that is not empty;
    - for "repo" placement: anything that is not below `<repo>/research/`, or a symlink on the way
      there (a repository could contain `research -> /somewhere`).
    """
    if not target.is_absolute():
        raise ProjectFolderError("The project folder must be an absolute path.")
    if repo_root is not None:
        cur = repo_root
        for part in target.relative_to(repo_root).parts:
            cur = cur / part
            if cur.is_symlink():
                raise ProjectFolderError(f"{cur} is a symbolic link; the project folder must be a real folder.", 403)
    resolved = target.resolve()
    if ".git" in resolved.parts:
        raise ProjectFolderError("A project folder cannot be inside a .git folder.", 403)
    for forbidden in (REPO_ROOT.resolve(), data_dir.resolve()):
        if resolved == forbidden or resolved.is_relative_to(forbidden):
            raise ProjectFolderError("A project folder cannot be inside the Coralfish folder or its data.", 403)
    if resolved == Path.home().resolve() or resolved == Path(resolved.anchor):
        raise ProjectFolderError("A project folder cannot be your home folder.", 403)
    if repo_root is not None:
        research = (repo_root / "research").resolve()
        if not resolved.is_relative_to(research) or resolved == research:
            raise ProjectFolderError("A project in a repository must be a folder below research/.", 403)
    if resolved.exists() and (not resolved.is_dir() or any(resolved.iterdir())):
        raise ProjectFolderError(f"{resolved} already exists and is not empty.", 409)
    return resolved


def check_existing(folder: Path, *, repo_root: Path | None = None) -> Path:
    """Re-check a stored folder before use: for "repo" placement no symlink may have appeared on the
    way from the repository to the folder, and it must still resolve inside `research/`."""
    if repo_root is None:
        return folder
    cur = repo_root
    try:
        parts = folder.relative_to(repo_root).parts
    except ValueError as e:
        raise ProjectFolderError("The project folder is no longer inside its repository.", 409) from e
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            raise ProjectFolderError(f"{cur} is a symbolic link; Coralfish will not use it.", 409)
    if not folder.resolve().is_relative_to((repo_root / "research").resolve()):
        raise ProjectFolderError("The project folder is no longer inside research/.", 409)
    return folder


# ---- creating a folder ------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def readme_text(name: str, description: str) -> str:
    body = f"# {name}\n\n"
    if description.strip():
        body += description.strip() + "\n\n"
    body += (
        "This folder is a Coralfish project. Agents write their notes, data, experiments and reports\n"
        "here as plain files. `canvas.json` holds the canvas layout and `.coralfish/` identifies the\n"
        "project; Coralfish manages both.\n"
    )
    return body


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_marker(folder: Path) -> dict[str, Any] | None:
    adopt_marker_dir(folder)
    for rel in (MARKER, LEGACY_MARKER):
        try:
            data = json.loads((folder / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _write_marker(folder: Path, data: dict[str, Any]) -> None:
    adopt_marker_dir(folder)
    (folder / MARKER_DIR).mkdir(exist_ok=True)
    _atomic_write(folder / MARKER, json.dumps(data, indent=2) + "\n")


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def display_path(path: Path) -> str:
    """The path with the home folder written as ~."""
    home = Path.home()
    return f"~/{path.relative_to(home).as_posix()}" if path.is_relative_to(home) else str(path)


def canvas_outline(folder: Path, limit: int = 60) -> list[dict[str, Any]]:
    """Positions and kinds of the root board's cards, for a thumbnail. Layout only: no content. An
    unreadable or invalid canvas.json gives an empty outline."""
    path = folder / CANVAS
    if path.is_symlink() or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cards = data.get("cards", {}) if isinstance(data, dict) else {}
        out = []
        for c in cards.values() if isinstance(cards, dict) else []:
            if not isinstance(c, dict) or c.get("board", "root") != "root":
                continue
            box = {k: c.get(k) for k in ("x", "y", "w", "h")}
            if all(isinstance(v, int | float) for v in box.values()):
                out.append({**box, "kind": str(c.get("kind", ""))[:20]})
            if len(out) >= limit:
                break
        return out
    except (OSError, ValueError):
        return []


def empty_canvas(title: str) -> dict[str, Any]:
    return {"v": 1, "boards": {"root": {"title": title}}, "cards": {}, "edges": []}


def lay_out(folder: Path, *, project_id: str, name: str, description: str, created_at: str | None = None) -> None:
    """Create the folder structure in an empty or new folder: the content folders, README.md, the
    marker and an empty canvas. Existing files are kept (used when copying an old workspace)."""
    folder.mkdir(parents=True, exist_ok=True)
    for d in WORKSPACE_DIRS:
        (folder / d).mkdir(exist_ok=True)
    marker = {"id": project_id, "created_at": created_at or _now()}
    readme = folder / README
    if not readme.exists():
        text = readme_text(name, description)
        _atomic_write(readme, text)
        marker["readme_sha256"] = _sha(text)
    _write_marker(folder, marker)
    if not (folder / CANVAS).exists():
        _atomic_write(folder / CANVAS, json.dumps(empty_canvas(name), indent=2) + "\n")


def sync_readme(folder: Path, name: str, description: str) -> bool:
    """Rewrite README.md after a rename or a new description, but only if it is still exactly what
    Coralfish last wrote. A README the human edited is left alone. Returns whether it was written."""
    marker = read_marker(folder)
    readme = folder / README
    if marker is None or not readme.is_file() or readme.is_symlink():
        return False
    if marker.get("readme_sha256") != _sha(readme.read_text(encoding="utf-8", errors="replace")):
        return False
    text = readme_text(name, description)
    _atomic_write(readme, text)
    marker["readme_sha256"] = _sha(text)
    _write_marker(folder, marker)
    return True


# ---- projects from before ADR 0009 ------------------------------------------------------------
def copy_legacy(src: Path, dest: Path, *, project_id: str, name: str, description: str) -> None:
    """Copy an old workspace into its new folder. The old folder is left in place. Symbolic links
    are skipped (the workspace never creates them)."""

    def _ignore(d: str, names: list[str]) -> list[str]:
        return [n for n in names if (Path(d) / n).is_symlink()]

    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest, symlinks=False, ignore=_ignore, dirs_exist_ok=True)
    lay_out(dest, project_id=project_id, name=name, description=description)


def legacy_entries(workspaces_dir: Path, projects: dict[str, tuple[str, bool]]) -> list[dict[str, Any]]:
    """Folders in `<data dir>/workspaces/`. `projects` maps id -> (name, moved). Each entry is
    `in_use` (its project still works from it), `moved` (copied to a new folder; this is the old
    copy) or `orphan` (no project in the database)."""
    if not workspaces_dir.is_dir():
        return []
    out = []
    for d in sorted(workspaces_dir.iterdir()):
        if d.is_symlink() or not d.is_dir() or not _LEGACY_RE.fullmatch(d.name):
            continue
        files = sum(1 for p in d.rglob("*") if p.is_file() and not p.is_symlink())
        if d.name in projects:
            name, moved = projects[d.name]
            state = "moved" if moved else "in_use"
        else:
            name, state = None, "orphan"
        out.append({"name": d.name, "project_name": name, "state": state, "files": files})
    return out


def delete_legacy(workspaces_dir: Path, name: str) -> None:
    if not _LEGACY_RE.fullmatch(name):
        raise ProjectFolderError("Unknown folder.", 404)
    d = workspaces_dir / name
    if d.is_symlink() or not d.is_dir():
        raise ProjectFolderError("Unknown folder.", 404)
    shutil.rmtree(d)


# ---- opening a folder -------------------------------------------------------------------------
def _run(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(argv, capture_output=True, timeout=15, check=False)  # noqa: S603 (argv list)


def reveal(folder: Path, target: Literal["finder", "vscode"]) -> None:
    """Show the folder in Finder or open it in VS Code. argv lists only; the path comes from the
    database, never from a request."""
    if not folder.is_dir():
        raise ProjectFolderError("The project folder does not exist.", 409)
    if sys.platform == "darwin":
        argv = ["open", "-R", str(folder)] if target == "finder" else ["open", "-a", "Visual Studio Code", str(folder)]
    elif target == "finder":
        if not shutil.which("xdg-open"):
            raise ProjectFolderError("No file manager command (xdg-open) found.", 501)
        argv = ["xdg-open", str(folder)]
    else:
        code = shutil.which("code")
        if not code:
            raise ProjectFolderError("VS Code's `code` command is not on PATH.", 501)
        argv = [code, str(folder)]
    try:
        result = _run(argv)
    except (OSError, subprocess.SubprocessError) as e:
        raise ProjectFolderError(f"Could not open the folder: {e}", 500) from e
    if result.returncode != 0:
        what = "VS Code is not installed" if target == "vscode" else "Could not open the folder"
        raise ProjectFolderError(f"{what}.", 409)
