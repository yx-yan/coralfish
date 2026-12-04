"""Shared adapter machinery: detection results, the per-run state and the streaming loop.

An adapter turns a `ModelRequest` into an argv list for one vendor CLI, starts it through
`CLIProcess`, parses the CLI's own structured event stream (JSON Lines) into `StreamEvent`s and
classifies failures. Adapters implement the same `ModelProvider` protocol as the API providers, so
the engine does not know whether it is talking to an API or to a CLI.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from app.gateway.process import CLIProcess, ProcessError, clean_env
from app.providers.base import GatewayBlocked, ModelRequest, ProviderError, StreamEvent, Usage

if TYPE_CHECKING:
    from app.gateway.gateway import AgentGateway

log = logging.getLogger("researchos.gateway")

Billing = Literal["subscription", "api", "unknown"]


@dataclass
class AuthInfo:
    # None means the CLI could not tell us (shown as "Unknown", never guessed).
    logged_in: bool | None = None
    method: str | None = None
    billing: Billing = "unknown"
    detail: str = ""


@dataclass
class Detection:
    installed: bool = False
    path: str | None = None
    version: str | None = None
    auth: AuthInfo = field(default_factory=AuthInfo)
    error: str | None = None
    checked_at: float = 0.0


@dataclass
class RunState:
    session_id: str | None = None
    streamed_text: bool = False
    text_parts: list[str] = field(default_factory=list)
    final_text: str | None = None
    usage: Usage | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    model: str | None = None


class CLIAdapter:
    id: str = ""
    label: str = ""
    binary: str = ""
    web_app: str = ""  # where Manual Chat sends the user instead
    probe_model: str = ""  # cheapest model for the verification probe ("" = the CLI's default)
    simulated = False

    def __init__(self, gateway: AgentGateway, binary: str | None = None):
        self.gw = gateway
        if binary:
            self.binary = binary

    # ModelProvider protocol ---------------------------------------------------------------------
    @property
    def name(self) -> str:
        return self.id

    def is_configured(self) -> bool:
        return self.gw.cached_enabled(self.id)

    # Implemented per vendor ---------------------------------------------------------------------
    async def detect_auth(self, path: str) -> AuthInfo:  # pragma: no cover - abstract
        raise NotImplementedError

    def build(self, path: str, request: ModelRequest, workdir: str) -> tuple[list[str], str, dict[str, str]]:
        """Return (argv, stdin text, extra environment)."""
        raise NotImplementedError  # pragma: no cover

    def handle(self, ev: dict[str, Any], run: RunState) -> list[StreamEvent]:
        raise NotImplementedError  # pragma: no cover

    def finish(self, run: RunState, returncode: int, stderr: str) -> None:
        """Called after the process exits. Raise to fail the call; otherwise `run` holds the answer."""
        raise NotImplementedError  # pragma: no cover

    # Shared ---------------------------------------------------------------------------------------
    async def after_run(self, path: str) -> None:
        """Optional hook after a successful run (e.g. refresh plan usage). No-op by default."""

    def version_argv(self, path: str) -> list[str]:
        return [path, "--version"]

    def which(self) -> str | None:
        return shutil.which(self.binary)

    supports_coding = False  # may run as a coding agent inside a worktree (ADR 0008 step 3)

    async def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]:
        if request.coding is not None and not self.supports_coding:
            raise ProviderError(f"{self.label} cannot run coding tasks in ResearchOS.", retryable=False)
        path = await self.gw.require_usable(self.id)
        # A coding run works in its worktree, which the engine owns; every other run gets an empty
        # temporary folder that is removed afterwards.
        workdir = request.coding.worktree if request.coding else tempfile.mkdtemp(prefix=f"researchos-{self.id}-")
        argv, stdin_text, extra_env = self.build(path, request, workdir)
        proc = CLIProcess(argv, cwd=workdir, env=clean_env(extra_env), stdin_text=stdin_text)
        run = RunState()
        started = time.time()
        try:
            try:
                await proc.start()
            except ProcessError as e:
                raise ProviderError(str(e), retryable=False) from e
            self.gw.sessions.started(self.id, proc.pid, request.model)
            async for line in proc.lines():
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue  # CLIs occasionally print plain-text notices on stdout
                if not isinstance(ev, dict):
                    continue
                try:
                    out = self.handle(ev, run)
                except GatewayBlocked as e:
                    e.started = True
                    e.usage = e.usage or run.usage
                    raise
                if run.session_id:
                    self.gw.sessions.update(proc.pid, run.session_id)
                for item in out:
                    yield item
            rc, stderr = await proc.finish()
            try:
                self.finish(run, rc, stderr)
            except GatewayBlocked as e:
                e.started = True
                e.usage = e.usage or run.usage
                raise
            if not run.streamed_text:
                text = run.final_text if run.final_text is not None else "".join(run.text_parts)
                if text:
                    yield StreamEvent("delta", text=text)
            self.gw.record_run(self.id, ok=True, seconds=time.time() - started, session_id=run.session_id)
            await self.after_run(path)
            yield StreamEvent("done", usage=run.usage, session_id=run.session_id)
        except ProviderError as e:
            self.gw.record_run(self.id, ok=False, seconds=time.time() - started, error=str(e))
            raise
        finally:
            await proc.kill()
            self.gw.sessions.ended(proc.pid)
            if request.coding is None:
                shutil.rmtree(workdir, ignore_errors=True)


def quota_words(text: str) -> bool:
    t = text.lower()
    return any(
        w in t
        for w in (
            "usage limit",
            "rate limit",
            "rate_limit",
            "quota",
            "resource_exhausted",
            "too many requests",
            "429",
            "limit reached",
            "out of credits",
        )
    )


def auth_words(text: str) -> bool:
    t = text.lower()
    return any(
        w in t
        for w in (
            "not logged in",
            "please log in",
            "please login",
            "login required",
            "unauthorized",
            "authenticat",
            "401",
        )
    )
