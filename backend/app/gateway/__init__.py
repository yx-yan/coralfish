"""Local Agent Gateway: runs the vendors' official CLIs under the user's own subscription login."""

from app.gateway.gateway import AgentGateway

CLI_IDS = ("claude_code", "codex_cli", "antigravity_cli", "gemini_cli")

__all__ = ["CLI_IDS", "AgentGateway"]
