"""Read-only view of a local git repository attached to a project (ADR 0008, step 1)."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import stat
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from app.services.workspace import AppError, confined_resolve

DENY_PATTERNS = (
    ".git",
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "*.keystore",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "credentials*",
    "*secret*",
)
_DENY_RE = re.compile("|".join(fnmatch.translate(p) for p in DENY_PATTERNS), re.IGNORECASE)
MAX_FILE_BYTES = 1_000_000
LIST_CACHE_S = 5.0
COMMAND_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
MAX_COMMANDS = 10
MAX_DATA_DIRS = 5


class RepoError(AppError):
    pass


@dataclass
class RepoEntry:
    path: str
    type: str  # file | dir
    size: int


def denied(rel: str) -> bool:
    return any(_DENY_RE.match(part) for part in rel.replace("\\", "/").split("/") if part)


def validate_repo_path(raw: str) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise RepoError("Give the absolute path of a local git repository.")
    p = Path(os.path.expanduser(raw.strip()))
    if not p.is_absolute():
        raise RepoError("The repository path must be absolute.")
    if not p.is_dir():
        raise RepoError("That folder does not exist.", 404)
    root = p.resolve()
    if not (root / ".git").exists():
        raise RepoError("That folder is not the root of a git repository (no .git).")
    return root


def validate_python(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw or any(c in raw for c in '"\\\n'):
        raise RepoError("Give the absolute path of a Python interpreter.")
    p = Path(os.path.expanduser(raw.strip()))
    if not p.is_absolute() or not p.is_file() or not os.access(p, os.X_OK):
        raise RepoError("That interpreter does not exist or is not executable.", 404)
    try:
        out = subprocess.run(
            [str(p), "-I", "-c", "import json, sys; print(json.dumps([sys.prefix, sys.base_prefix, sys.version]))"],
            capture_output=True,
            timeout=20,
            check=True,
            env={"PATH": "/usr/bin:/bin"},
        ).stdout
        prefix, base_prefix, version = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise RepoError(f"Could not run that interpreter: {e}") from e
    prefixes = list(dict.fromkeys(str(Path(x).resolve()) for x in (prefix, base_prefix)))
    for x in prefixes:
        if Path(x) in (Path.home(), Path("/")):
            raise RepoError(f"The interpreter's prefix {x} is too broad to grant read access to.")
    return {"python": str(p), "prefixes": prefixes, "version": version.split()[0]}


def validate_pythonpath(raw: list[str], repo_root: Path) -> list[str]:
    out = []
    for item in raw:
        if not isinstance(item, str) or not item.strip() or len(item) > 200:
            raise RepoError("Each PYTHONPATH entry must be a folder inside the repository.")
        rel = PurePosixPath(item.strip().replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts or any(c in item for c in '"\n'):
            raise RepoError(f"PYTHONPATH entry '{item}' must be relative to the repository, without '..'.")
        if not (repo_root / rel).is_dir():
            raise RepoError(f"'{item}' is not a folder in the repository.", 404)
        out.append(rel.as_posix())
    return out


def validate_test_commands(raw: dict[str, str]) -> dict[str, list[str]]:
    if not isinstance(raw, dict) or len(raw) > MAX_COMMANDS:
        raise RepoError(f"Give at most {MAX_COMMANDS} test commands, each as name: command line.")
    out: dict[str, list[str]] = {}
    for name, line in raw.items():
        if not isinstance(name, str) or not COMMAND_NAME.match(name):
            raise RepoError(f"Command name '{name}' must be 1-32 lowercase letters, digits, '-' or '_'.")
        if not isinstance(line, str) or not line.strip() or len(line) > 1000 or "\0" in line:
            raise RepoError(f"'{name}' needs a command line of at most 1000 characters.")
        try:
            argv = shlex.split(line)
        except ValueError as e:
            raise RepoError(f"'{name}': {e}") from e
        if len(argv) > 40:
            raise RepoError(f"'{name}' has more than 40 arguments.")
        head, rest = argv[0], argv[1:]
        if head != "{python}":
            exe = Path(head)
            if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
                raise RepoError(f"'{name}' must start with {{python}} or the absolute path of an executable.")
        if any("{" in a or "}" in a for a in rest):
            raise RepoError(f"'{name}': only {{python}} is a placeholder, and only as the first word.")
        out[name] = argv
    return out


def validate_data_dirs(raw: list[str], forbidden: list[Path]) -> list[str]:
    if not isinstance(raw, list) or len(raw) > MAX_DATA_DIRS:
        raise RepoError(f"Give at most {MAX_DATA_DIRS} data folders.")
    home = Path.home().resolve()
    out = []
    for item in raw:
        if not isinstance(item, str) or not item.strip() or any(c in item for c in '"\\\n\0'):
            raise RepoError("Each data folder must be an absolute path.")
        p = Path(os.path.expanduser(item.strip()))
        if not p.is_absolute() or not p.is_dir():
            raise RepoError(f"'{item}' is not an existing folder (give an absolute path).", 404)
        p = p.resolve()
        if p == home or home.is_relative_to(p):
            raise RepoError(f"'{p}' is too broad: it contains your home folder.")
        if p.is_relative_to(home) and p.relative_to(home).parts[0].startswith("."):
            raise RepoError(f"'{p}' is inside a hidden folder of your home, where credentials are kept.")
        for f in forbidden:
            f = f.resolve()
            if p == f or p.is_relative_to(f) or f.is_relative_to(p):
                raise RepoError(f"'{p}' overlaps {f}, which jobs may not read this way.")
        out.append(str(p))
    return list(dict.fromkeys(out))


class RepoView:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self._files: list[str] | None = None
        self._files_set: frozenset[str] = frozenset()
        self._sizes: dict[str, int] = {}
        self._files_at = 0.0

    @property
    def name(self) -> str:
        return self.root.name

    def files(self) -> list[str]:
        if self._files is not None and time.monotonic() - self._files_at < LIST_CACHE_S:
            return self._files
        try:
            out = subprocess.run(
                ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                cwd=self.root,
                capture_output=True,
                timeout=30,
                check=True,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_OPTIONAL_LOCKS": "0"},
            ).stdout
        except (OSError, subprocess.SubprocessError) as e:
            raise RepoError(f"Could not list the repository with git: {e}", 500) from e
        root_str = str(self.root)
        dir_ok: dict[str, bool] = {"": True}

        def safe_dir(rel_dir: str) -> bool:
            if rel_dir in dir_ok:
                return dir_ok[rel_dir]
            parent, _, _ = rel_dir.rpartition("/")
            ok = safe_dir(parent) and not os.path.islink(f"{root_str}/{rel_dir}")
            dir_ok[rel_dir] = ok
            return ok

        visible: list[str] = []
        sizes: dict[str, int] = {}
        seen: set[str] = set()
        for raw_name in out.split(b"\0"):
            if not raw_name:
                continue
            rel = raw_name.decode("utf-8", errors="replace")
            if rel in seen or ".." in rel.split("/") or denied(rel):
                continue
            seen.add(rel)
            parent, _, _ = rel.rpartition("/")
            if not safe_dir(parent):
                continue
            try:
                st = os.lstat(f"{root_str}/{rel}")
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                visible.append(rel)
                sizes[rel] = st.st_size
        visible.sort()
        self._files = visible
        self._files_set = frozenset(visible)
        self._sizes = sizes
        self._files_at = time.monotonic()
        return self._files

    def resolve(self, rel: str) -> Path:
        cur, parts = confined_resolve(self.root, rel, allow_root=True, err_cls=RepoError, label="repository")
        if parts and denied("/".join(parts)):
            raise RepoError("This path is hidden from agents (git internals or secrets).", 403)
        return cur

    def _norm(self, rel: str) -> str:
        return "/".join(part for part in PurePosixPath(rel.strip().replace("\\", "/")).parts if part not in ("", "."))

    def list(
        self, prefix: str = "", limit: int = 300, allow: Callable[[str], bool] | None = None
    ) -> tuple[list[RepoEntry], bool]:
        self.resolve(prefix or ".")
        base = self._norm(prefix)
        lead = f"{base}/" if base else ""
        dirs: dict[str, None] = {}
        entries: list[RepoEntry] = []
        for f in self.files():
            if not f.startswith(lead) or (allow is not None and not allow(f)):
                continue
            rest = f[len(lead) :]
            if "/" in rest:
                dirs.setdefault(lead + rest.split("/", 1)[0], None)
            else:
                entries.append(RepoEntry(f, "file", self._sizes.get(f, 0)))
        if base and not dirs and not entries:
            raise RepoError("Folder not found (or nothing visible in it).", 404)
        out = [RepoEntry(d, "dir", 0) for d in dirs] + entries
        return out[:limit], len(out) > limit

    def read_text(
        self, rel: str, max_bytes: int = 20_000, allow: Callable[[str], bool] | None = None
    ) -> tuple[str, bool]:
        norm = self._norm(rel)
        path = self.resolve(rel)
        self.files()
        if norm not in self._files_set:
            raise RepoError("File not found, or ignored by git and therefore not visible.", 404)
        if allow is not None and not allow(norm):
            raise RepoError("This file is outside the task's read permission.", 403)
        with open(path, "rb") as fh:
            raw = fh.read(max_bytes + 1)
        if b"\0" in raw[:8192]:
            raise RepoError("Binary file: not readable as text.", 415)
        return raw[:max_bytes].decode("utf-8", errors="replace"), len(raw) > max_bytes

    def search(
        self, query: str, path_glob: str = "", limit: int = 50, allow: Callable[[str], bool] | None = None
    ) -> tuple[list[str], bool]:
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise RepoError("Search needs a query of 1-200 characters.")
        needle = query.strip()
        self.files()
        try:
            proc = subprocess.run(
                ["git", "grep", "-F", "-i", "-I", "-n", "--untracked", "-e", needle],
                cwd=self.root,
                capture_output=True,
                timeout=30,
                check=False,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"},
            )
        except (OSError, subprocess.SubprocessError):
            proc = None
        hits: list[str] = []
        if proc is not None and proc.returncode in (0, 1):
            for raw_line in proc.stdout.decode("utf-8", errors="replace").splitlines():
                parts = raw_line.split(":", 2)
                if len(parts) < 3:
                    continue
                f, lineno, text = parts
                if f not in self._files_set or self._sizes.get(f, 0) > MAX_FILE_BYTES:
                    continue
                if (path_glob and not fnmatch.fnmatch(f, path_glob)) or (allow is not None and not allow(f)):
                    continue
                hits.append(f"{f}:{lineno}: {text.strip()[:200]}")
                if len(hits) > limit:
                    return hits[:limit], True
            return hits, False
        needle_low = needle.lower()
        for f in self._files or []:
            if self._sizes.get(f, 0) > MAX_FILE_BYTES:
                continue
            if (path_glob and not fnmatch.fnmatch(f, path_glob)) or (allow is not None and not allow(f)):
                continue
            try:
                raw = (self.root / f).read_bytes()
            except OSError:
                continue
            if b"\0" in raw[:8192]:
                continue
            for i, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
                if needle_low in line.lower():
                    hits.append(f"{f}:{i}: {line.strip()[:200]}")
                    if len(hits) > limit:
                        return hits[:limit], True
        return hits, False

    def folders(self, depth: int = 2, allow: Callable[[str], bool] | None = None) -> str:
        counts: dict[str, int] = {}
        files = [f for f in self.files() if allow is None or allow(f)]
        for f in files:
            parts = f.split("/")[:-1]
            for d in range(1, min(depth, len(parts)) + 1):
                key = "/".join(parts[:d]) + "/"
                counts[key] = counts.get(key, 0) + 1
        top = sum(1 for f in files if "/" not in f)
        return "\n".join([f"./ ({top} files)", *(f"{k} ({n} files)" for k, n in sorted(counts.items()))])

    def tree(self, max_chars: int = 12_000, allow: Callable[[str], bool] | None = None) -> str:
        lines, used = [], 0
        files = [f for f in self.files() if allow is None or allow(f)]
        for i, f in enumerate(files):
            line = f"{f} ({_fmt_size(self._sizes.get(f, -1))})"
            if used + len(line) + 1 > max_chars:
                lines.append(f"... {len(files) - i} more files: use repo.list")
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines)


def _fmt_size(n: int) -> str:
    if n < 0:
        return "?"
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"
