"""Builds provider adapters from settings and estimates cost from a user-editable price table."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.config import REPO_ROOT, Settings
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import ModelProvider, ProviderError
from app.providers.gemini_provider import GeminiProvider
from app.providers.mock import MockProvider
from app.providers.openai_provider import OpenAIProvider

PROVIDER_LABELS = {
    "openai": "OpenAI API",
    "anthropic": "Anthropic API",
    "gemini": "Google Gemini API",
    "deepseek": "DeepSeek API",
    "openai_compatible": "OpenAI-compatible API",
    "mock": "Mock (simulated)",
}

PRICING_FILE = REPO_ROOT / "config" / "pricing.json"


@dataclass
class Price:
    input_per_mtok: float
    output_per_mtok: float


class PriceTable:
    """USD per million tokens. Models missing from the table have cost 'unavailable'."""

    def __init__(self, path: Path = PRICING_FILE):
        self._prices: dict[str, Price] = {}
        if path.exists():
            raw = json.loads(path.read_text())
            for model, p in raw.get("models", {}).items():
                self._prices[model] = Price(float(p["input_per_mtok"]), float(p["output_per_mtok"]))

    def estimate(self, model: str, tokens_in: int | None, tokens_out: int | None) -> float | None:
        p = self._prices.get(model)
        if p is None or tokens_in is None or tokens_out is None:
            return None
        return tokens_in / 1e6 * p.input_per_mtok + tokens_out / 1e6 * p.output_per_mtok


class ProviderRegistry:
    def __init__(self, settings: Settings, overrides: dict[str, ModelProvider] | None = None):
        def key(s):
            return s.get_secret_value() if s is not None else None

        self.mock = MockProvider(settings.mock_delay_ms)
        self._providers: dict[str, ModelProvider] = {
            "mock": self.mock,
            "openai": OpenAIProvider(key(settings.openai_api_key)),
            "anthropic": AnthropicProvider(key(settings.anthropic_api_key)),
            "gemini": GeminiProvider(key(settings.gemini_api_key)),
            # DeepSeek speaks the OpenAI Chat Completions format at its own base URL.
            "deepseek": OpenAIProvider(
                key(settings.deepseek_api_key), name="deepseek", base_url=settings.deepseek_base_url
            ),
            "openai_compatible": OpenAIProvider(
                key(settings.openai_compatible_api_key),
                name="openai_compatible",
                base_url=settings.openai_compatible_base_url,
            ),
        }
        self._providers.update(overrides or {})
        self.prices = PriceTable()

    def resolve(self, provider: str, mode: str) -> ModelProvider:
        """Mock mode always routes to the mock provider, whatever the agent's configured provider."""
        if mode != "live":
            return self.mock
        p = self._providers.get(provider)
        if p is None:
            raise ProviderError(f"Unknown provider '{provider}'.", retryable=False)
        return p

    def status(self) -> list[dict]:
        return [
            {"id": pid, "label": PROVIDER_LABELS.get(pid, pid), "configured": p.is_configured()}
            for pid, p in self._providers.items()
        ]
