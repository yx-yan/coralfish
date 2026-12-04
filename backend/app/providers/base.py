"""Provider-agnostic model interface.

Business logic only ever sees `ModelRequest` and `StreamEvent`. Provider names, model ids and keys
live in agent configuration and settings, never in orchestration code.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass
class ChatTurn:
    role: Literal["user", "assistant"]
    content: str


@dataclass
class ModelRequest:
    system: str
    messages: list[ChatTurn]
    model: str
    max_output_tokens: int = 4000
    # Provider-neutral reasoning depth: "low" | "high" | "max", or None for the provider default.
    reasoning_effort: str | None = None
    # Hints for the mock provider only. Real providers ignore this field entirely.
    metadata: dict[str, Any] = field(default_factory=dict)
    # A coding task (ADR 0008 step 3): the CLI works inside this worktree under a sandbox profile.
    # Only adapters that support coding (Codex) accept it; others refuse the request.
    coding: CodingRun | None = None


@dataclass
class CodingRun:
    """Where and how a coding CLI may work. Every path is absolute and was validated by the engine."""

    worktree: str
    readable: list[str] = field(default_factory=list)  # extra read-only folders (the interpreter)
    private_tmp: str = ""  # the only writable folder outside the worktree; HOME and TMPDIR for commands
    path: list[str] = field(default_factory=list)  # PATH for commands run inside the sandbox
    pythonpath: list[str] = field(default_factory=list)  # absolute folders inside the worktree


@dataclass
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class StreamEvent:
    # "thinking" carries no text: it only signals that a reasoning model is still working.
    type: Literal["delta", "thinking", "done"]
    text: str = ""
    usage: Usage | None = None
    # Vendor CLI session id (subscription adapters only), reported with "done".
    session_id: str | None = None


class ProviderError(Exception):
    """A model call failed. `retryable` tells the engine whether trying again can help."""

    def __init__(self, message: str, *, retryable: bool = True, usage: Usage | None = None):
        super().__init__(message)
        self.retryable = retryable
        # Tokens already billed for a call that still failed (e.g. truncated output), if known.
        self.usage = usage


class ProviderNotConfigured(ProviderError):
    def __init__(self, provider: str):
        super().__init__(
            f"Provider '{provider}' has no API key configured. Add it to .env or switch the project to Mock mode.",
            retryable=False,
        )


class GatewayBlocked(ProviderError):
    """A subscription CLI call must not run (or must stop) for a reason a human has to resolve.

    kind: "quota" (plan limit reached), "billing" (the call could cost extra or the billing route is
    unconfirmed), "auth" (not signed in through the vendor's own tool) or "disabled" (the adapter is
    not allowed in this deployment). Never retried automatically; the workflow pauses instead.
    """

    def __init__(
        self,
        kind: Literal["quota", "billing", "auth", "disabled"],
        message: str,
        *,
        resets_at: int | None = None,
        started: bool = False,
        usage: Usage | None = None,
    ):
        super().__init__(message, retryable=False, usage=usage)
        self.kind = kind
        self.resets_at = resets_at
        # True when a subprocess was already started (a model request may have been sent).
        self.started = started


class ModelProvider(Protocol):
    name: str
    simulated: bool

    def is_configured(self) -> bool: ...

    def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]: ...
