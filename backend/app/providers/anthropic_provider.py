"""Anthropic Messages API adapter (official `anthropic` SDK, API-key auth only)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import anthropic

from app.providers.base import (
    ModelRequest,
    ProviderError,
    ProviderNotConfigured,
    StreamEvent,
    Usage,
)

# Server-side refusal fallback, routed by refusal category. Only sent for models that accept it.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


class AnthropicProvider:
    name = "anthropic"
    simulated = False

    def __init__(self, api_key: str | None, client: anthropic.AsyncAnthropic | None = None):
        self._key = api_key
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._key) or self._client is not None

    def _get_client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            if not self._key:
                raise ProviderNotConfigured(self.name)
            self._client = anthropic.AsyncAnthropic(api_key=self._key)
        return self._client

    async def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]:
        client = self._get_client()
        kwargs = dict(
            model=request.model,
            max_tokens=request.max_output_tokens,
            system=request.system,
            messages=[{"role": m.role, "content": m.content} for m in request.messages],
        )
        if request.model in _FALLBACK_MODELS:
            kwargs["betas"] = [_FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        try:
            async with client.beta.messages.stream(**kwargs) as stream:
                async for text in stream.text_stream:
                    yield StreamEvent(type="delta", text=text)
                final = await stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise ProviderError(f"Anthropic rejected the API key ({e.status_code}).", retryable=False) from e
        except anthropic.BadRequestError as e:
            raise ProviderError(f"Anthropic bad request: {e.message}", retryable=False) from e
        except anthropic.RateLimitError as e:
            raise ProviderError("Anthropic rate limit reached.", retryable=True) from e
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Anthropic API error {e.status_code}.", retryable=e.status_code >= 500) from e
        except anthropic.APIConnectionError as e:
            raise ProviderError("Could not reach the Anthropic API.", retryable=True) from e

        u = final.usage
        usage = Usage(input_tokens=getattr(u, "input_tokens", None), output_tokens=getattr(u, "output_tokens", None))
        if final.stop_reason == "refusal":
            raise ProviderError("The model declined this request (stop_reason=refusal).", retryable=False, usage=usage)
        if final.stop_reason == "max_tokens":
            raise ProviderError(
                f"The reply was cut off at the output limit ({request.max_output_tokens} tokens). "
                "Raise the agent's max output tokens.",
                retryable=False,
                usage=usage,
            )
        yield StreamEvent(type="done", usage=usage)
