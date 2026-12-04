"""Gemini adapter with a stand-in client object (google-genai has no transport hook we can mock cleanly)."""

from __future__ import annotations

from types import SimpleNamespace

from app.providers.base import ChatTurn, ModelRequest
from app.providers.gemini_provider import GeminiProvider


class FakeModels:
    def __init__(self):
        self.calls = []

    async def generate_content_stream(self, *, model, contents, config):
        self.calls.append((model, contents, config))

        async def gen():
            yield SimpleNamespace(text="Hel", usage_metadata=None)
            yield SimpleNamespace(
                text="lo", usage_metadata=SimpleNamespace(prompt_token_count=5, candidates_token_count=2)
            )

        return gen()


async def test_gemini_stream_maps_roles_and_usage():
    models = FakeModels()
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    p = GeminiProvider(None, client=client)
    req = ModelRequest(system="sys", messages=[ChatTurn("user", "q"), ChatTurn("assistant", "a")], model="g")
    events = [e async for e in p.stream(req)]
    assert "".join(e.text for e in events if e.type == "delta") == "Hello"
    assert events[-1].usage.input_tokens == 5 and events[-1].usage.output_tokens == 2
    _, contents, config = models.calls[0]
    assert [c.role for c in contents] == ["user", "model"]
    assert config.system_instruction == "sys"
