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


class ModelProvider(Protocol):
    name: str
    simulated: bool

    def is_configured(self) -> bool: ...

    def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]: ...
