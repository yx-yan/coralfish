"""Async subprocess handling for the vendor CLIs.

Rules: argv lists only (never a shell string), the prompt goes through stdin, every process runs in
its own process group so cancellation also stops anything it spawned, and the environment is passed
explicitly so API keys from the parent process never reach a CLI by accident.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from collections.abc import AsyncIterator, Iterable

# Environment variables that would switch a CLI from the user's subscription login to per-token
# billing (or to another cloud account). They are always removed before a CLI is started.
BILLING_ENV_VARS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "CODEX_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENAI_USE_VERTEXAI",
    "GOOGLE_GENAI_USE_GCA",
    "GOOGLE_CLOUD_PROJECT",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "DEEPSEEK_API_KEY",
    "OPENAI_COMPATIBLE_API_KEY",
)


def clean_env(extra: dict[str, str] | None = None, drop: Iterable[str] = BILLING_ENV_VARS) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in set(drop)}
    env.update(extra or {})
    return env


class ProcessError(Exception):
    def __init__(self, message: str, returncode: int | None = None, stderr: str = ""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


class CLIProcess:
    """One CLI run: start, iterate stdout lines, then `finish()` for the exit code and stderr tail."""

    STDERR_TAIL = 4000

    def __init__(self, argv: list[str], *, cwd: str, env: dict[str, str], stdin_text: str | None):
        if not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("argv must be a non-empty list of strings")
        self.argv = argv
        self.cwd = cwd
        self.env = env
        self.stdin_text = stdin_text
        self.proc: asyncio.subprocess.Process | None = None
        self._stderr = bytearray()
        self._stderr_task: asyncio.Task[None] | None = None

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    async def start(self) -> None:
        try:
            self.proc = await asyncio.create_subprocess_exec(
                *self.argv,
                stdin=asyncio.subprocess.PIPE if self.stdin_text is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.cwd,
                env=self.env,
                start_new_session=True,  # own process group: kill() reaches child processes too
                limit=32 * 1024 * 1024,  # one JSON line can carry a long reply
            )
        except FileNotFoundError as e:
            raise ProcessError(f"Executable not found: {self.argv[0]}") from e
        self._stderr_task = asyncio.create_task(self._drain_stderr())
        if self.stdin_text is not None and self.proc.stdin is not None:
            try:
                self.proc.stdin.write(self.stdin_text.encode())
                await self.proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                self.proc.stdin.close()

    async def _drain_stderr(self) -> None:
        assert self.proc is not None and self.proc.stderr is not None
        while chunk := await self.proc.stderr.read(4096):
            self._stderr += chunk
            if len(self._stderr) > self.STDERR_TAIL * 4:
                del self._stderr[: -self.STDERR_TAIL]

    async def lines(self) -> AsyncIterator[str]:
        assert self.proc is not None and self.proc.stdout is not None
        while True:
            raw = await self.proc.stdout.readline()
            if not raw:
                return
            line = raw.decode(errors="replace").strip()
            if line:
                yield line

    async def finish(self) -> tuple[int, str]:
        assert self.proc is not None
        rc = await self.proc.wait()
        if self._stderr_task is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._stderr_task, timeout=2)
        return rc, self.stderr_tail()

    def stderr_tail(self) -> str:
        return self._stderr.decode(errors="replace")[-self.STDERR_TAIL :].strip()

    async def kill(self, grace_s: float = 3.0) -> None:
        """Stop the process group: SIGTERM, then SIGKILL after `grace_s`. Safe to call twice."""
        p = self.proc
        if p is None or p.returncode is not None:
            if self._stderr_task is not None and not self._stderr_task.done():
                self._stderr_task.cancel()
            return
        for sig, wait in ((signal.SIGTERM, grace_s), (signal.SIGKILL, 2.0)):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, sig)
            try:
                await asyncio.wait_for(p.wait(), timeout=wait)
                break
            except TimeoutError:
                continue
        if self._stderr_task is not None and not self._stderr_task.done():
            self._stderr_task.cancel()


async def run_capture(
    argv: list[str], *, timeout_s: float = 15.0, env: dict[str, str] | None = None
) -> tuple[int, str]:
    """Run a short command (e.g. `--version`) and return (exit code, stdout+stderr)."""
    proc = CLIProcess(argv, cwd=os.getcwd(), env=env or clean_env(), stdin_text=None)
    await proc.start()
    out: list[str] = []
    try:
        async with asyncio.timeout(timeout_s):
            async for line in proc.lines():
                out.append(line)
            rc, err = await proc.finish()
    except TimeoutError:
        await proc.kill(0.5)
        raise ProcessError(f"{argv[0]} did not answer within {timeout_s:.0f} s") from None
    finally:
        await proc.kill(0.5)
    text = "\n".join(out)
    if err:
        text = f"{text}\n{err}" if text else err
    return rc, text
