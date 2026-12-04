"""Anthropic adapter against a mocked HTTP transport (no network, no key)."""

from __future__ import annotations

import json

import anthropic
import httpx2 as httpx
import pytest

from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import ChatTurn, ModelRequest, ProviderError


def _events(stop_reason: str = "end_turn") -> bytes:
    msg = {
        "id": "m",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 0},
    }
    evs = [
        ("message_start", {"type": "message_start", "message": msg}),
        (
            "content_block_start",
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        ),
        (
            "content_block_delta",
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi there"}},
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": {"output_tokens": 3},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    return b"".join(f"event: {e}\ndata: {json.dumps(d)}\n\n".encode() for e, d in evs)


def _provider(stop_reason: str = "end_turn", seen: list | None = None) -> AnthropicProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append((dict(request.headers), json.loads(request.content)))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=_events(stop_reason))

    client = anthropic.AsyncAnthropic(
        api_key="test", max_retries=0, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    return AnthropicProvider("test", client=client)


REQ = ModelRequest(system="sys", messages=[ChatTurn("user", "hello")], model="claude-opus-5-5")


async def test_streams_text_and_reports_usage():
    seen: list = []
    events = [e async for e in _provider(seen=seen).stream(REQ)]
    assert "".join(e.text for e in events if e.type == "delta") == "Hi there"
    assert events[-1].usage.input_tokens == 11 and events[-1].usage.output_tokens == 3
    headers, body = seen[0]
    assert body["system"] == "sys" and body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in headers.get("anthropic-beta", "")


async def test_refusal_is_a_non_retryable_error():
    with pytest.raises(ProviderError) as e:
        [x async for x in _provider("refusal").stream(REQ)]
    assert e.value.retryable is False
