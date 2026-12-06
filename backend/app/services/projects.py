"""Project folders (ADR 0009): `<projects dir>/<slug>/` ("own") or `<repo>/research/<slug>/` ("repo").

ADR 0011 adds "folder": a folder the owner already has, opened as the project and worked on in
place. Coralfish then writes only its marker, canvas and a `.gitignore` under `.coralfish/`.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any, Literal

from app.config import REPO_ROOT
from app.models import iso, utcnow
from app.services.workspace import WORKSPACE_DIRS, AppError, atomic_write

SLUG_MAX = 60
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MARKER_DIR = ".coralfish"
MARKER = f"{MARKER_DIR}/project.json"
CANVAS = "canvas.json"
README = "README.md"
PLACEMENTS = ("own", "repo", "folder")
_OUTLINE_CACHE: dict[Path, tuple[int, int, list[dict[str, Any]]]] = {}


class ProjectFolderError(AppError):
    pass


def slugify(name: str) -> str:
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
    if not (parent / base).exists():
        return base
    for n in range(2, 1000):
        suffix = f"-{n}"
        cand = base[: SLUG_MAX - len(suffix)].rstrip("-") + suffix
        if not (parent / cand).exists():
            return cand
    raise ProjectFolderError("Could not find a free folder name.", 409)


def check_target(target: Path, *, data_dir: Path, repo_root: Path | None = None) -> Path:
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


def check_open_folder(raw: str, *, data_dir: Path) -> Path:
    """An existing folder the owner opens as an in-place project (ADR 0011). Refused: anything that is
    not a real folder, the home folder or a filesystem root, a folder inside `.git`, and any folder
    that contains or is inside the Coralfish checkout or its data (agents could then read the database)."""
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise ProjectFolderError("Give the absolute path of the folder to open.")
    target = Path(raw.strip()).expanduser()
    if not target.is_absolute():
        raise ProjectFolderError("The folder must be an absolute path.")
    if target.is_symlink():
        raise ProjectFolderError(f"{target} is a symbolic link; choose the real folder.", 403)
    if not target.is_dir():
        raise ProjectFolderError(f"{target} is not an existing folder.", 404)
    resolved = target.resolve()
    if ".git" in resolved.parts or MARKER_DIR in resolved.parts:
        raise ProjectFolderError("A project folder cannot be inside a .git or .coralfish folder.", 403)
    if resolved == Path.home().resolve() or resolved == Path(resolved.anchor):
        raise ProjectFolderError("Choose a project folder, not your home folder or a disk root.", 403)
    for own in (REPO_ROOT.resolve(), data_dir.resolve()):
        if resolved == own or resolved.is_relative_to(own) or own.is_relative_to(resolved):
            raise ProjectFolderError(
                "This folder is, contains or is inside the Coralfish folder or its data; choose another.", 403
            )
    return resolved


def canvas_home(folder: Path, placement: str) -> Path:
    """The folder that holds `canvas.json`: the project folder, or `.coralfish/` for an in-place project
    so the owner's own files at the root are never mistaken for the canvas."""
    return folder / MARKER_DIR if placement == "folder" else folder


def check_existing(folder: Path, *, repo_root: Path | None = None) -> Path:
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


def readme_text(name: str, description: str) -> str:
    body = f"# {name}\n\n"
    if description.strip():
        body += description.strip() + "\n\n"
    return body + (
        "This folder is a Coralfish project. Agents write their notes, data, experiments and reports\n"
        "here as plain files. `canvas.json` holds the canvas layout and `.coralfish/` identifies the\n"
        "project; Coralfish manages both.\n"
    )


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_marker(folder: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((folder / MARKER).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_marker(folder: Path, data: dict[str, Any]) -> None:
    atomic_write(folder / MARKER, json.dumps(data, indent=2) + "\n")


def display_path(path: Path) -> str:
    home = Path.home()
    return f"~/{path.relative_to(home).as_posix()}" if path.is_relative_to(home) else str(path)


def canvas_outline(folder: Path, limit: int = 60) -> list[dict[str, Any]]:
    path = folder / CANVAS
    if path.is_symlink():
        return []
    try:
        st = path.stat()
    except OSError:
        return []
    cached = _OUTLINE_CACHE.get(path)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cards = data.get("cards", {}) if isinstance(data, dict) else {}
        out: list[dict[str, Any]] = []
        for c in cards.values() if isinstance(cards, dict) else []:
            if not isinstance(c, dict) or c.get("board", "root") != "root":
                continue
            box = {k: c.get(k) for k in ("x", "y", "w", "h")}
            if all(isinstance(v, int | float) and not isinstance(v, bool) for v in box.values()):
                out.append({**box, "kind": str(c.get("kind", ""))[:20]})
            if len(out) >= limit:
                break
    except (OSError, ValueError):
        out = []
    _OUTLINE_CACHE[path] = (st.st_mtime_ns, st.st_size, out)
    return out


def empty_canvas(title: str) -> dict[str, Any]:
    return {"v": 1, "boards": {"root": {"title": title}}, "cards": {}, "edges": []}


def lay_out(folder: Path, *, project_id: str, name: str, description: str, created_at: str | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for d in WORKSPACE_DIRS:
        (folder / d).mkdir(exist_ok=True)
    marker = {"id": project_id, "created_at": created_at or iso(utcnow())}
    readme = folder / README
    if not readme.exists():
        text = readme_text(name, description)
        atomic_write(readme, text)
        marker["readme_sha256"] = _sha(text)
    _write_marker(folder, marker)
    if not (folder / CANVAS).exists():
        atomic_write(folder / CANVAS, json.dumps(empty_canvas(name), indent=2) + "\n")


def lay_out_in_place(folder: Path, *, project_id: str, name: str, created_at: str | None = None) -> None:
    """Mark an existing folder as an in-place project. Only `.coralfish/` is written; it ignores itself
    in git so the owner's `git status` stays clean."""
    marker = {"id": project_id, "placement": "folder", "created_at": created_at or iso(utcnow())}
    _write_marker(folder, marker)
    ignore = folder / MARKER_DIR / ".gitignore"
    if not ignore.exists():
        atomic_write(ignore, "# Coralfish project data; not part of your files.\n*\n")
    home = canvas_home(folder, "folder")
    if not (home / CANVAS).exists():
        atomic_write(home / CANVAS, json.dumps(empty_canvas(name), indent=2) + "\n")


def sync_readme(folder: Path, name: str, description: str) -> bool:
    marker = read_marker(folder)
    readme = folder / README
    if marker is None or not readme.is_file() or readme.is_symlink():
        return False
    if marker.get("readme_sha256") != _sha(readme.read_text(encoding="utf-8", errors="replace")):
        return False
    text = readme_text(name, description)
    atomic_write(readme, text)
    marker["readme_sha256"] = _sha(text)
    _write_marker(folder, marker)
    return True


def _run(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(argv, capture_output=True, timeout=15, check=False)


def reveal(folder: Path, target: Literal["finder", "vscode"]) -> None:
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
