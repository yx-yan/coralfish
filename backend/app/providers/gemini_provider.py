"""Google Gemini API adapter (official `google-genai` SDK, API-key auth only)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.providers.base import (
    ModelRequest,
    ProviderError,
    ProviderNotConfigured,
    StreamEvent,
    Usage,
)


class GeminiProvider:
    name = "gemini"
    simulated = False

    def __init__(self, api_key: str | None, client: genai.Client | None = None):
        self._key = api_key
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._key) or self._client is not None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not self._key:
                raise ProviderNotConfigured(self.name)
            self._client = genai.Client(api_key=self._key)
        return self._client

    async def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]:
        client = self._get_client()
        contents = [
            types.Content(role="user" if m.role == "user" else "model", parts=[types.Part(text=m.content)])
            for m in request.messages
        ]
        config = types.GenerateContentConfig(
            system_instruction=request.system, max_output_tokens=request.max_output_tokens
        )
        usage = Usage()
        try:
            stream = await client.aio.models.generate_content_stream(
                model=request.model, contents=contents, config=config
            )
            async for chunk in stream:
                meta = getattr(chunk, "usage_metadata", None)
                if meta is not None and meta.prompt_token_count is not None:
                    usage = Usage(input_tokens=meta.prompt_token_count, output_tokens=meta.candidates_token_count)
                if chunk.text:
                    yield StreamEvent(type="delta", text=chunk.text)
        except genai_errors.ClientError as e:
            retryable = getattr(e, "code", None) == 429
            raise ProviderError(f"Gemini request rejected ({getattr(e, 'code', '?')}).", retryable=retryable) from e
        except genai_errors.ServerError as e:
            raise ProviderError("Gemini server error.", retryable=True) from e
        yield StreamEvent(type="done", usage=usage)
