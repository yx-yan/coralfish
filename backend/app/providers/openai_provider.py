"""OpenAI Chat Completions adapter. Also serves any OpenAI-compatible endpoint (base_url)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import openai

from app.providers.base import (
    ModelRequest,
    ProviderError,
    ProviderNotConfigured,
    StreamEvent,
    Usage,
)


class OpenAIProvider:
    simulated = False

    def __init__(
        self,
        api_key: str | None,
        *,
        name: str = "openai",
        base_url: str | None = None,
        client: openai.AsyncOpenAI | None = None,
    ):
        self.name = name
        self._key = api_key
        self._base_url = base_url
        self._client = client

    def is_configured(self) -> bool:
        if self._client is not None:
            return True
        if self.name == "openai_compatible":
            return bool(self._key and self._base_url)
        return bool(self._key)

    def _get_client(self) -> openai.AsyncOpenAI:
        if self._client is None:
            if not self.is_configured():
                raise ProviderNotConfigured(self.name)
            self._client = openai.AsyncOpenAI(api_key=self._key, base_url=self._base_url)
        return self._client

    async def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]:
        client = self._get_client()
        messages = [{"role": "system", "content": request.system}] + [
            {"role": m.role, "content": m.content} for m in request.messages
        ]
        # OpenAI's current models take max_completion_tokens; many compatible servers only know max_tokens.
        limit_key = "max_completion_tokens" if self.name == "openai" else "max_tokens"
        usage = Usage()
        finish_reason = None
        try:
            resp = await client.chat.completions.create(
                model=request.model,
                messages=messages,
                stream=True,
                stream_options={"include_usage": True},
                **{limit_key: request.max_output_tokens},
                **({"reasoning_effort": request.reasoning_effort} if request.reasoning_effort else {}),
            )
            async for chunk in resp:
                if chunk.usage is not None:
                    usage = Usage(input_tokens=chunk.usage.prompt_tokens, output_tokens=chunk.usage.completion_tokens)
                for choice in chunk.choices or []:
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
                    if choice.delta and getattr(choice.delta, "reasoning_content", None):
                        # DeepSeek and similar stream their reasoning separately; we only keep the answer.
                        yield StreamEvent(type="thinking")
                    if choice.delta and choice.delta.content:
                        yield StreamEvent(type="delta", text=choice.delta.content)
        except openai.AuthenticationError as e:
            raise ProviderError(f"{self.name} rejected the API key.", retryable=False) from e
        except openai.BadRequestError as e:
            raise ProviderError(f"{self.name} bad request: {e.message}", retryable=False) from e
        except openai.RateLimitError as e:
            raise ProviderError(f"{self.name} rate limit or quota reached.", retryable=True) from e
        except openai.APIStatusError as e:
            raise ProviderError(f"{self.name} API error {e.status_code}.", retryable=e.status_code >= 500) from e
        except openai.APIConnectionError as e:
            raise ProviderError(f"Could not reach the {self.name} API.", retryable=True) from e
        if finish_reason == "length":
            # Retrying the same request would be cut off again, so this is not retryable.
            raise ProviderError(
                f"The reply was cut off at the output limit ({request.max_output_tokens} tokens). "
                "Raise the agent's max output tokens.",
                retryable=False,
                usage=usage,
            )
        yield StreamEvent(type="done", usage=usage)
