"""Builds provider adapters from settings and estimates cost from a user-editable price table."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.config import REPO_ROOT, Settings
from app.gateway import AgentGateway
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

MODES = ("mock", "subscription", "manual", "live", "local")
# Where Manual Chat sends a prompt for an agent assigned to each CLI.
WEB_APPS = {
    "claude_code": "Claude (claude.ai)",
    "codex_cli": "ChatGPT (chatgpt.com)",
    "gemini_cli": "Gemini (gemini.google.com)",
    "antigravity_cli": "Gemini (gemini.google.com)",
    "manual": "ChatGPT, Claude or Gemini",
}


@dataclass
class Route:
    """Where one call goes. `provider is None` means Manual Chat: the human relays the prompt."""

    provider: ModelProvider | None
    billing: Literal["simulated", "subscription", "api", "manual"]
    manual_target: str = ""
    manual_reason: str = ""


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
    def __init__(
        self,
        settings: Settings,
        overrides: dict[str, ModelProvider] | None = None,
        gateway: AgentGateway | None = None,
    ):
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
        self.settings = settings
        self.gateway = gateway or AgentGateway(settings)

    async def route(self, provider: str, cli: str, mode: str) -> Route:
        """Pick the backend for one call. Never falls back to a paid API.

        subscription: the agent's CLI if the gateway allows it, otherwise Manual Chat (no cost).
        manual: always Manual Chat. live: the agent's API provider, only if paid APIs are allowed.
        """
        if mode == "mock":
            return Route(self.mock, "simulated")
        if mode == "manual" or (mode == "subscription" and cli == "manual"):
            return Route(None, "manual", WEB_APPS.get(cli, WEB_APPS["manual"]), "Project is in Manual Chat mode.")
        if mode == "subscription":
            ok, reason = await self.gateway.usable(cli)
            if ok:
                return Route(self.gateway.adapters[cli], "subscription")
            return Route(None, "manual", WEB_APPS.get(cli, WEB_APPS["manual"]), reason)
        if mode == "live":
            if not self.settings.allow_paid_api:
                raise ProviderError(
                    "Paid API mode is turned off (RESEARCHOS_ALLOW_PAID_API=false). "
                    "Use Subscription or Manual Chat mode.",
                    retryable=False,
                )
            return Route(self.resolve(provider, "live"), "api")
        if mode == "local":
            raise ProviderError("Local Model Mode (Ollama) is planned and not available yet.", retryable=False)
        raise ProviderError(f"Unknown mode '{mode}'.", retryable=False)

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
