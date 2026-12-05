"""Read-only view of a local git repository attached to a project (ADR 0008, step 1).

ResearchOS never copies, moves or writes the repository. Agents see only the files that git itself
would show: tracked files plus untracked files that are not ignored (`git ls-files --cached --others
--exclude-standard`). Ignored data and run outputs (for example `runs/`) are therefore invisible.
On top of that, secrets patterns and `.git/` are always hidden, symbolic links are never followed,
and binary files are not read.

Every path goes through `RepoView.resolve`, with the same rules as `Workspace.resolve`: relative
paths only, no `..`, no NUL bytes, no symbolic link anywhere along the path, and the resolved
target must stay inside the repository.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

# Never shown to agents, even when tracked by git.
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
MAX_FILE_BYTES = 1_000_000  # larger files are not searched
LIST_CACHE_S = 5.0


class RepoError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class RepoEntry:
    path: str
    type: str  # file | dir
    size: int


def denied(rel: str) -> bool:
    """True when any part of the path matches a secrets pattern or is `.git`."""
    return any(fnmatch.fnmatch(part.lower(), pat) for part in PurePosixPath(rel).parts for pat in DENY_PATTERNS)


def validate_repo_path(raw: str) -> Path:
    """The path a human may attach: an absolute, existing git working tree without symlinked root."""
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
    """The interpreter a human sets for coding tasks: absolute, executable, and runnable. Its
    `sys.prefix` and `sys.base_prefix` become the only extra folders the sandbox may read."""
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
        if Path(x) == Path.home() or Path(x) == Path("/"):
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


COMMAND_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
MAX_COMMANDS = 10
MAX_DATA_DIRS = 5


def validate_test_commands(raw: dict[str, str]) -> dict[str, list[str]]:
    """Test commands a human names for jobs (ADR 0008 step 4): {name: command line}. A line is split
    like a shell would split it, but never run by a shell. `{python}` (the project's interpreter) is
    the only placeholder and may only start the command; anything else must be an absolute path to an
    executable. Agents choose a name, never the arguments."""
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
    """Folders outside the repository that jobs may read (data sets). Never the home folder or a
    folder above it, a hidden folder in it (credentials live there), or ResearchOS's own data."""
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
        self._files_at = 0.0

    @property
    def name(self) -> str:
        return self.root.name

    # ---- which files exist -------------------------------------------------------------------
    def files(self) -> list[str]:
        """Visible files (relative POSIX paths), sorted. Cached for a few seconds."""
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
        names = {n.decode("utf-8", errors="replace") for n in out.split(b"\0") if n}
        visible = []
        for rel in names:
            if denied(rel):
                continue
            try:
                p = self.resolve(rel)
            except RepoError:
                continue
            if p.is_file():
                visible.append(rel)
        self._files = sorted(visible)
        self._files_at = time.monotonic()
        return self._files

    def resolve(self, rel: str) -> Path:
        if not isinstance(rel, str) or "\x00" in rel:
            raise RepoError("A relative repository path is required.")
        p = PurePosixPath(rel.strip().replace("\\", "/"))
        if p.is_absolute() or any(part == ".." for part in p.parts) or p.parts[:1] == ("~",):
            raise RepoError("Path is outside the repository.", 403)
        parts = [part for part in p.parts if part not in ("", ".")]
        cur = self.root
        for part in parts:
            cur = cur / part
            if cur.is_symlink():
                raise RepoError("Symbolic links in the repository are not followed.", 403)
        resolved = cur.resolve()
        if resolved != self.root and not resolved.is_relative_to(self.root):
            raise RepoError("Path is outside the repository.", 403)
        if parts and denied("/".join(parts)):
            raise RepoError("This path is hidden from agents (git internals or secrets).", 403)
        return cur

    def _norm(self, rel: str) -> str:
        return "/".join(part for part in PurePosixPath(rel.strip().replace("\\", "/")).parts if part not in ("", "."))

    # ---- reading -------------------------------------------------------------------------------
    def list(
        self, prefix: str = "", limit: int = 300, allow: Callable[[str], bool] | None = None
    ) -> tuple[list[RepoEntry], bool]:
        """Direct children of a folder: sub-folders and files. Returns (entries, truncated).
        `allow` limits the files considered (a task's read scope)."""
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
                entries.append(RepoEntry(f, "file", (self.root / f).stat().st_size))
        if base and not dirs and not entries:
            raise RepoError("Folder not found (or nothing visible in it).", 404)
        out = [RepoEntry(d, "dir", 0) for d in dirs] + entries
        return out[:limit], len(out) > limit

    def read_text(
        self, rel: str, max_bytes: int = 20_000, allow: Callable[[str], bool] | None = None
    ) -> tuple[str, bool]:
        norm = self._norm(rel)
        path = self.resolve(rel)
        if norm not in set(self.files()):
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
        """Fixed-string, case-insensitive search. Returns ('path:line: text' lines, truncated)."""
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise RepoError("Search needs a query of 1-200 characters.")
        needle = query.strip().lower()
        hits: list[str] = []
        for f in self.files():
            if (path_glob and not fnmatch.fnmatch(f, path_glob)) or (allow is not None and not allow(f)):
                continue
            p = self.root / f
            try:
                if p.stat().st_size > MAX_FILE_BYTES:
                    continue
                raw = p.read_bytes()
            except OSError:
                continue
            if b"\0" in raw[:8192]:
                continue
            for i, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
                if needle in line.lower():
                    hits.append(f"{f}:{i}: {line.strip()[:200]}")
                    if len(hits) > limit:
                        return hits[:limit], True
        return hits, False

    def folders(self, depth: int = 2, allow: Callable[[str], bool] | None = None) -> str:
        """Folders down to `depth` levels with their file counts: a short map for later read rounds."""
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
        """Every visible file with its size, one per line, for prompts. Agents can then name the files
        they need in their first read round instead of listing folders round by round."""
        lines, used = [], 0
        files = [f for f in self.files() if allow is None or allow(f)]
        for i, f in enumerate(files):
            line = f"{f} ({_size(self.root / f)})"
            if used + len(line) + 1 > max_chars:
                lines.append(f"... {len(files) - i} more files: use repo.list")
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines)


def _size(path: Path) -> str:
    try:
        n = path.stat().st_size
    except OSError:
        return "?"
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"
