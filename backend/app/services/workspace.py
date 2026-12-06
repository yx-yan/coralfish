"""Per-project file workspace.

Every path that reaches the filesystem goes through `Workspace.resolve`, which rejects absolute
paths, `..` segments, NUL bytes and symbolic links anywhere along the path, then checks that the
fully resolved target is still inside the workspace root.

An *in-place* workspace (ADR 0011) is a folder the owner already had, opened as the project: it has
no fixed subfolders, `canvas.json` at its root is an ordinary file, and nothing under `.git/` or
`.coralfish/` can be written through it.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from app.services import pdftext

WORKSPACE_DIRS = (
    "context",
    "literature",
    "notes",
    "data",
    "experiments",
    "figures",
    "reports",
    "documents",
    "decisions",
)
PROTECTED_DIRS = frozenset({"documents"})
RESERVED_NAMES = frozenset({"canvas.json", ".coralfish"})
IN_PLACE_RESERVED = frozenset({".coralfish"})
RECORD_DIRS = ("reports", "decisions")
IN_PLACE_RECORDS = ".coralfish"
# Folders a listing of an in-place workspace skips: installed dependencies and caches.
SKIP_DIRS = frozenset({"node_modules", "__pycache__", "venv", "site-packages"})
MAX_LIST_ENTRIES = 5_000
TEXT_SUFFIXES = frozenset(
    {".md", ".txt", ".csv", ".json", ".py", ".tex", ".bib", ".yaml", ".yml", ".toml", ".ts", ".js", ".html", ".pdf"}
)
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


class AppError(Exception):
    """Domain error with an HTTP status code, handled uniformly at the API boundary."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class WorkspaceError(AppError):
    pass


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def confined_resolve(
    root: Path,
    rel: str,
    *,
    allow_root: bool = False,
    err_cls: type[AppError] = WorkspaceError,
    label: str = "project workspace",
) -> tuple[Path, list[str]]:
    if not isinstance(rel, str) or "\x00" in rel or (not allow_root and not rel.strip()):
        raise err_cls(f"A relative {label} path is required.")
    p = PurePosixPath(rel.strip().replace("\\", "/"))
    if p.is_absolute() or any(part == ".." for part in p.parts) or p.parts[:1] == ("~",):
        raise err_cls(f"Path is outside the {label}.", 403)
    parts = [part for part in p.parts if part not in ("", ".")]
    if not parts and not allow_root:
        raise err_cls(f"A relative {label} path is required.")
    cur = root
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            raise err_cls(f"Symbolic links are not allowed in the {label}.", 403)
    resolved = cur.resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise err_cls(f"Path is outside the {label}.", 403)
    return cur, parts


@dataclass
class FileEntry:
    path: str
    type: str  # file | dir
    size: int
    modified: str


def sanitize_filename(name: str) -> str:
    base = PurePosixPath(name.replace("\\", "/")).name
    base = _SAFE_NAME.sub("_", base).strip(" .")
    if not base:
        raise WorkspaceError("Invalid file name.")
    return base[:120]


class Workspace:
    def __init__(self, root: Path, *, in_place: bool = False):
        self.root = root.resolve()
        self.in_place = in_place

    def ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if self.in_place:
            return
        for d in WORKSPACE_DIRS:
            (self.root / d).mkdir(exist_ok=True)

    # -------------------------------------------------------------------------------------------
    def resolve(self, rel: str) -> Path:
        cur, _ = confined_resolve(self.root, rel, err_cls=WorkspaceError, label="project workspace")
        return cur

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    @staticmethod
    def top_dir(rel: str) -> str:
        return PurePosixPath(rel.replace("\\", "/")).parts[0]

    def _check_not_reserved(self, path: Path) -> None:
        if path == self.root:
            return
        rel = self.rel(path)
        reserved = IN_PLACE_RESERVED if self.in_place else RESERVED_NAMES
        if rel.split("/")[0].lower() in reserved:
            raise WorkspaceError(f"'{rel}' is managed by Coralfish and cannot be changed here.", 403)
        if any(part.lower() == ".git" for part in rel.split("/")):
            raise WorkspaceError(f"'{rel}' is inside a .git folder and cannot be changed.", 403)

    def write_record(self, kind: str, name: str, content: str) -> str:
        """Write a platform record (a report or a decision). An in-place project keeps them in
        `.coralfish/<kind>/`, which git ignores, so the owner's folder only holds their own work."""
        if kind not in RECORD_DIRS:
            raise WorkspaceError(f"Unknown record folder '{kind}'.")
        if not self.in_place:
            return self.write_text(f"{kind}/{name}", content, overwrite=True)
        rel = f"{IN_PLACE_RECORDS}/{kind}/{sanitize_filename(name)}"
        atomic_write(self.resolve(rel), content)
        return rel

    # -------------------------------------------------------------------------------------------
    def list(self) -> list[FileEntry]:
        out: list[FileEntry] = []
        skip = SKIP_DIRS if self.in_place else frozenset()
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            if len(out) >= MAX_LIST_ENTRIES:
                break
            d = Path(dirpath)
            dirnames[:] = sorted(
                n for n in dirnames if not (d / n).is_symlink() and not n.startswith(".") and n not in skip
            )
            for n in dirnames:
                st = (d / n).stat()
                out.append(FileEntry(self.rel(d / n), "dir", 0, _mtime(st.st_mtime)))  # noqa: PERF401
            for n in sorted(filenames):
                f = d / n
                if f.is_symlink() or n.startswith("."):
                    continue
                st = f.stat()
                out.append(FileEntry(self.rel(f), "file", st.st_size, _mtime(st.st_mtime)))
        return out[:MAX_LIST_ENTRIES]

    def exists(self, rel: str) -> bool:
        return self.resolve(rel).exists()

    def read_text(self, rel: str, max_bytes: int = 200_000) -> tuple[str, bool]:
        path = self.resolve(rel)
        if not path.is_file():
            raise WorkspaceError("File not found.", 404)
        if path.suffix.lower() == ".pdf":  # its extracted text, with page markers
            try:
                raw = pdftext.extract(path).encode("utf-8")[: max_bytes + 1]
            except pdftext.PdfTextError as e:
                raise WorkspaceError(str(e), 422) from e
            truncated = len(raw) > max_bytes
            return raw[:max_bytes].decode("utf-8", errors="ignore"), truncated
        with open(path, "rb") as fh:
            raw = fh.read(max_bytes + 1)
        truncated = len(raw) > max_bytes
        return raw[:max_bytes].decode("utf-8", errors="replace"), truncated

    def read_bytes(self, rel: str) -> bytes:
        path = self.resolve(rel)
        if not path.is_file():
            raise WorkspaceError("File not found.", 404)
        return path.read_bytes()

    def write_text(self, rel: str, content: str, *, overwrite: bool = False) -> str:
        return self.write_bytes(rel, content.encode("utf-8"), overwrite=overwrite)

    def write_bytes(self, rel: str, data: bytes, *, overwrite: bool = False) -> str:
        path = self.resolve(rel)
        if path == self.root:
            raise WorkspaceError("Cannot write to the workspace root.")
        self._check_not_reserved(path)
        if path.exists() and not overwrite:
            raise WorkspaceError(f"'{self.rel(path)}' already exists.", 409)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Re-check after mkdir: a symlink could not have been created through our API, but be strict.
        self.resolve(self.rel(path))
        flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if overwrite else os.O_EXCL)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags, 0o644)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return self.rel(path)

    def delete(self, rel: str) -> None:
        path = self.resolve(rel)
        if path == self.root or (not self.in_place and path.parent == self.root and path.name in WORKSPACE_DIRS):
            raise WorkspaceError("Top-level workspace folders cannot be deleted.", 403)
        self._check_not_reserved(path)
        if not path.exists():
            raise WorkspaceError("File not found.", 404)
        if path.is_dir():
            if any(path.iterdir()):
                raise WorkspaceError("Folder is not empty.", 409)
            path.rmdir()
        else:
            path.unlink()


def _mtime(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
