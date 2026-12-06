"""Sandboxed commands from the repository (ADR 0008, step 4).

A job runs one command that the human named in the project settings, never a shell string, in a
worktree. Everything below was chosen after real tests on macOS 27 (see
`docs/provider-compatibility.md`, "Jobs"):

- `sandbox-exec` with a generated profile denies all network (loopback included), denies writes
  everywhere except the job's own folders, and denies reads under `/Users`, `/Volumes` and the
  temporary folders, except the worktree, the interpreter's prefix, the job's folders and data
  folders the human listed. Ancestors of those folders allow only `stat`, which Python needs.
  Child processes inherit the profile, including ones that leave the process group.
- macOS refuses to lower `RLIMIT_AS`, `RLIMIT_DATA` and `RLIMIT_RSS`, so memory is watched instead:
  the runner sums the resident memory of every process it has seen descend from the job and kills
  them all past the limit. Sampling is periodic, so a fast allocation can overshoot before the kill.
- `RLIMIT_CPU` (per process), `RLIMIT_FSIZE`, `RLIMIT_NOFILE` and `RLIMIT_CORE` hold.
- A wall-clock limit and cancellation kill the process group and every descendant seen, including
  one that called `setsid`.

There is no fallback: where the sandbox is unavailable (Linux, CI), jobs do not run.
"""

from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
# Folders whose contents a job may not read unless a more specific rule allows it.
DENY_READ = ("/Users", "/Volumes", "/private/tmp", "/private/var/folders")
POLL_S = 0.25
LOG_TAIL_CHARS = 4000


class JobError(Exception):
    pass


def available() -> tuple[bool, str]:
    if sys.platform != "darwin":
        return False, "Jobs need the macOS sandbox (sandbox-exec); this system has none."
    if not Path(SANDBOX_EXEC).exists():
        return False, f"{SANDBOX_EXEC} is missing."
    return True, ""


@dataclass
class JobLimits:
    wall_s: float = 600.0
    cpu_s: int = 1200  # per process
    mem_mb: int = 4096  # all processes of the job together
    file_mb: int = 512  # largest file a job may write
    open_files: int = 1024


EXPERIMENT_DEFAULTS = {"wall_min": 120, "mem_gb": 8}
EXPERIMENT_BOUNDS = {"wall_min": (1, 24 * 60), "mem_gb": (1, 256)}


def experiment_limits(raw: dict[str, Any]) -> dict[str, int]:
    """Validate the experiment limits the human sets: wall-clock minutes and memory in GB."""
    out = dict(EXPERIMENT_DEFAULTS)
    for key, value in (raw or {}).items():
        if key not in EXPERIMENT_BOUNDS:
            raise JobError(f"Unknown experiment limit '{key}': use wall_min or mem_gb.")
        lo, hi = EXPERIMENT_BOUNDS[key]
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise JobError(f"{key} must be a whole number from {lo} to {hi}.")
        out[key] = value
    return out


def limits_for_experiment(stored: dict[str, Any] | None) -> JobLimits:
    lim = {**EXPERIMENT_DEFAULTS, **(stored or {})}
    wall = lim["wall_min"] * 60
    return JobLimits(
        wall_s=float(wall),
        cpu_s=int(wall * max(1, os.cpu_count() or 1)),  # per process; the wall clock is the real cap
        mem_mb=lim["mem_gb"] * 1024,
        file_mb=4096,
        open_files=4096,
    )


@dataclass
class JobSpec:
    argv: list[str]
    cwd: Path  # the worktree; readable, not writable
    out_dir: Path  # writable: the log and anything the command writes with {out}
    readable: list[str] = field(default_factory=list)  # interpreter prefixes, data folders
    pythonpath: list[str] = field(default_factory=list)
    path: list[str] = field(default_factory=list)
    limits: JobLimits = field(default_factory=JobLimits)
    env: dict[str, str] = field(default_factory=dict)  # human-set variables from the command line

    @classmethod
    def from_repo_settings(
        cls,
        rs: dict[str, Any] | None,
        *,
        argv: list[str],
        cwd: Path,
        out_dir: Path,
        limits: JobLimits | None = None,
        env: dict[str, str] | None = None,
    ) -> JobSpec:
        rs = rs or {}
        prefixes = list(rs.get("prefixes") or [])
        return cls(
            argv=argv,
            cwd=cwd,
            out_dir=out_dir,
            readable=prefixes + list(rs.get("data_dirs") or []),
            pythonpath=[str(cwd / x) for x in rs.get("pythonpath") or []],
            path=[f"{p}/bin" for p in prefixes],
            limits=limits or JobLimits(),
            env=env or {},
        )


def output_files(out_dir: Path) -> list[tuple[str, Path]]:
    """Files written by a job into its output folder (excluding sandbox internals and tmp/)."""
    if not out_dir.is_dir():
        return []
    out: list[tuple[str, Path]] = []
    for p in sorted(out_dir.rglob("*")):
        rel = p.relative_to(out_dir).as_posix()
        if p.is_symlink() or not p.is_file() or rel in ("sandbox.sb", "output.log") or rel.startswith("tmp/"):
            continue
        out.append((rel, p))
    return out


@dataclass
class JobResult:
    # succeeded | failed (non-zero exit) | timeout | memory | cancelled | error
    status: str
    exit_code: int | None
    duration_s: float
    peak_mem_mb: float
    log_tail: str
    log_path: str
    stray_killed: int = 0  # descendants still alive after the main process ended

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "exit_code": self.exit_code,
            "duration_s": round(self.duration_s, 2),
            "peak_mem_mb": round(self.peak_mem_mb, 1),
            "log_tail": self.log_tail,
            "log_path": self.log_path,
            "stray_killed": self.stray_killed,
        }


# ---- the sandbox profile --------------------------------------------------------------------------
def _real(p: str | Path) -> str:
    out = os.path.realpath(p)
    if not os.path.isabs(out) or any(c in out for c in '"\\\n\r\0'):
        raise JobError(f"Path {p!r} cannot be used in a sandbox profile.")
    return out


def _ancestors(paths: list[str]) -> list[str]:
    out: set[str] = set()
    for p in paths:
        q = os.path.dirname(p)
        while q and q != "/":
            out.add(q)
            q = os.path.dirname(q)
    return sorted(out)


def profile(cwd: str, readable: list[str], writable: list[str]) -> str:
    """The sandbox profile for a job. Later rules take precedence over earlier ones."""
    cwd = _real(cwd)
    readable = [_real(p) for p in readable]
    writable = [_real(p) for p in writable]

    def subpaths(ps: list[str]) -> str:
        return " ".join(f'(subpath "{p}")' for p in ps)

    lines = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        "(deny file-write*)",
        f'(allow file-write* {subpaths(writable)} (literal "/dev/null") (literal "/dev/tty"))',
        f"(deny file-read* {subpaths(list(DENY_READ))})",
        f"(allow file-read* {subpaths([cwd, *readable, *writable])})",
    ]
    meta = _ancestors([cwd, *readable, *writable])
    if meta:
        lines.append("(allow file-read-metadata " + " ".join(f'(literal "{p}")' for p in meta) + ")")
    return "\n".join(lines) + "\n"


# ---- processes ------------------------------------------------------------------------------------
def _ps() -> list[tuple[int, int, int, str]]:
    """(pid, ppid, rss_kb, start time) of every process."""
    try:
        out = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid=,rss=,lstart="], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
            rows.append((int(parts[0]), int(parts[1]), int(parts[2]), parts[3].strip()))
    return rows


class _Tree:
    """Every process seen descending from the job's root, keyed by (pid, start time) so a reused
    pid is never mistaken for one of the job's processes."""

    def __init__(self, root: int):
        self.root = root
        self.seen: set[tuple[int, str]] = set()

    def update(self) -> float:
        """Record new descendants; return the job's resident memory in MB."""
        rows = _ps()
        children: dict[int, list[tuple[int, int, str]]] = {}
        by_pid = {}
        for pid, ppid, rss, start in rows:
            children.setdefault(ppid, []).append((pid, rss, start))
            by_pid[pid] = (rss, start)
        if self.root in by_pid:
            self.seen.add((self.root, by_pid[self.root][1]))
        stack = [self.root]
        while stack:
            for pid, _, start in children.get(stack.pop(), []):
                if (pid, start) not in self.seen:
                    self.seen.add((pid, start))
                    stack.append(pid)
        alive = [(pid, by_pid[pid][0]) for pid, start in self.seen if pid in by_pid and by_pid[pid][1] == start]
        return sum(rss for _, rss in alive) / 1024

    def alive(self) -> list[int]:
        current = {pid: start for pid, _, _, start in _ps()}
        return [pid for pid, start in self.seen if current.get(pid) == start and pid != os.getpid()]

    def kill(self) -> int:
        try:
            os.killpg(self.root, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        n = 0
        for pid in self.alive():
            try:
                os.kill(pid, signal.SIGKILL)
                n += 1
            except (ProcessLookupError, PermissionError):
                pass
        return n


def _env(spec: JobSpec, tmp: Path) -> dict[str, str]:
    env = {
        "PATH": ":".join([*spec.path, "/usr/bin", "/bin"]),
        "HOME": str(tmp),
        "TMPDIR": str(tmp),
        "MPLCONFIGDIR": str(tmp),
        "LANG": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
    }
    if spec.pythonpath:
        env["PYTHONPATH"] = ":".join(spec.pythonpath)
    return {**spec.env, **env}  # the sandbox's own variables always win


def _limit(kind: int, value: int) -> None:
    _, hard = resource.getrlimit(kind)
    if hard != resource.RLIM_INFINITY:
        value = min(value, hard)
    resource.setrlimit(kind, (value, value if hard == resource.RLIM_INFINITY else hard))


def tail(path: Path, chars: int = LOG_TAIL_CHARS) -> str:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - chars * 4))
            text = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return text[-chars:]


def run(spec: JobSpec, cancel: threading.Event | None = None) -> JobResult:
    """Run a job to completion (blocking). Call it from a worker thread."""
    ok, why = available()
    if not ok:
        raise JobError(why)
    if not spec.argv or not all(isinstance(a, str) and "\0" not in a for a in spec.argv):
        raise JobError("A job needs an argv list of strings.")
    out_dir = Path(spec.out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    tmp = out_dir / "tmp"
    tmp.mkdir(parents=True)
    log_path = out_dir / "output.log"
    sb = profile(str(spec.cwd), spec.readable, [str(out_dir)])
    (out_dir / "sandbox.sb").write_text(sb)
    lim = spec.limits

    def preexec() -> None:  # runs in the child before exec
        _limit(resource.RLIMIT_CPU, lim.cpu_s)
        _limit(resource.RLIMIT_FSIZE, lim.file_mb * 1024 * 1024)
        _limit(resource.RLIMIT_NOFILE, lim.open_files)
        _limit(resource.RLIMIT_CORE, 0)

    start = time.monotonic()
    with log_path.open("wb") as log:
        try:
            proc = subprocess.Popen(  # noqa: S603 - argv list from the human's allowlist, no shell
                [SANDBOX_EXEC, "-f", str(out_dir / "sandbox.sb"), *spec.argv],
                cwd=spec.cwd,
                env=_env(spec, tmp),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=preexec,  # noqa: PLW1509 - setrlimit must run in the child
                close_fds=True,
            )
        except OSError as e:
            return JobResult("error", None, 0.0, 0.0, f"Could not start: {e}", str(log_path))
        tree = _Tree(proc.pid)
        status = None
        peak = 0.0
        while proc.poll() is None:
            peak = max(peak, tree.update())
            if peak > lim.mem_mb:
                status = "memory"
            elif time.monotonic() - start > lim.wall_s:
                status = "timeout"
            elif cancel is not None and cancel.is_set():
                status = "cancelled"
            if status:
                tree.kill()
                break
            elapsed = time.monotonic() - start
            cap = min(1.0, lim.wall_s / 4)
            time.sleep(POLL_S if elapsed < 2.0 else (min(0.5, cap) if elapsed < 10.0 else cap))
        code = proc.wait()
    stray = tree.kill()  # anything left running in the background, e.g. after setsid
    if status is None:
        status = "succeeded" if code == 0 else "failed"
    text = tail(log_path)
    if status == "memory":
        text += f"\n[Coralfish: stopped, memory above {lim.mem_mb} MB]"
    elif status == "timeout":
        text += f"\n[Coralfish: stopped after the {lim.wall_s:.0f} s wall-clock limit]"
    elif status == "cancelled":
        text += "\n[Coralfish: cancelled by the human]"
    elif code is not None and code < 0 and -code == signal.SIGXCPU:
        text += f"\n[Coralfish: a process used more than {lim.cpu_s} s of CPU time]"
    shutil.rmtree(tmp, ignore_errors=True)
    return JobResult(status, code, time.monotonic() - start, peak, text, str(log_path), stray)
