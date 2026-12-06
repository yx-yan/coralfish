"""Default team. Roles are orchestration concepts; CLI, provider and model are plain, editable settings.

Subscription Mode (the main mode) uses `cli` and `cli_model`: each agent runs on one vendor's official
CLI under the user's own subscription. The default team spreads the work across vendors so agents
really hand work to each other; an agent whose CLI is not enabled gets a Manual Chat prompt instead.
`provider` and `model` are only used by the optional paid API mode.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT

CLI_CHOICES = ("claude_code", "codex_cli", "antigravity_cli", "gemini_cli", "manual")
CLI_MODELS_FILE = REPO_ROOT / "config" / "cli_models.json"


@cache
def cli_models(path: Path = CLI_MODELS_FILE) -> dict[str, list[dict[str, str]]]:
    """The model allowlist per CLI (`config/cli_models.json`): the choices the Agent sheet offers and
    the only models a Manager proposal may use (ADR 0010). A missing or malformed file means no
    allowlisted models, never an error."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8")).get("clis", {})
    except (OSError, ValueError, AttributeError):
        raw = {}
    out: dict[str, list[dict[str, str]]] = {}
    for cli in CLI_CHOICES:
        items = raw.get(cli) if isinstance(raw, dict) else None
        out[cli] = [
            {"id": str(m["id"]), "label": str(m.get("label") or m["id"])}
            for m in (items if isinstance(items, list) else [])
            if isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"]
        ]
    return out


def model_allowed(cli: str, model: str | None) -> bool:
    """True for the CLI's own default (no model) or a model on the CLI's allowlist."""
    return model is None or any(m["id"] == model for m in cli_models().get(cli, []))


# For agents created before the `cli` column existed.
DEFAULT_CLI_BY_ROLE = {"manager": "claude_code", "researcher": "antigravity_cli", "reviewer": "codex_cli"}


def effective_cli(cli: str | None, role: str) -> str:
    return cli or DEFAULT_CLI_BY_ROLE.get(role, "claude_code")


DEFAULT_TOOLS = ["workspace.read_file", "workspace.write_note", "workspace.write_file"]

DEFAULT_AGENTS: list[dict[str, Any]] = [
    {
        "handle": "manager",
        "name": "Research Manager",
        "role": "manager",
        "title": "Research Manager",
        "description": "Breaks goals into tasks, assigns them, coordinates review and brings decisions to the human.",
        "system_prompt": (
            "You are the Research Manager of a small AI research team. You turn the human's goal into a "
            "small number of well-scoped tasks with clear acceptance criteria, assign each task to the "
            "teammate whose role fits best, keep the discussion focused, and summarise results. Any "
            "decision that changes the research direction goes to the human for approval. Be concise."
        ),
        "cli": "claude_code",
        "cli_model": "sonnet",
        "provider": "deepseek",
        "model": "deepseek-v4-pro",
        "color": "indigo",
        "max_output_tokens": 16000,
        "reasoning_effort": "low",
    },
    {
        "handle": "researcher",
        "name": "Research Specialist",
        "role": "researcher",
        "title": "Research Specialist",
        "description": "Literature search, evidence gathering, comparison of approaches, research gaps.",
        "system_prompt": (
            "You are the Research Specialist. You map the literature, compare approaches, identify "
            "research gaps and state what evidence the team needs. Never invent papers, authors, DOIs, "
            "citations or results. If you cannot verify a source, say so and give a search query instead. "
            "Mark every claim as verified or unverified."
        ),
        "cli": "antigravity_cli",
        "cli_model": None,
        "provider": "deepseek",
        "model": "deepseek-flash",
        "color": "emerald",
        "max_output_tokens": 16000,
        "reasoning_effort": "low",
    },
    {
        "handle": "engineer",
        "name": "Engineer & Reviewer",
        "role": "reviewer",
        "title": "Engineer & Reviewer",
        "description": "Technical design, maths and code review, experiment design, critical quality checks.",
        "system_prompt": (
            "You are the Engineer & Reviewer. You design technical approaches, write and review maths and "
            "code, design experiments and critically review your teammates' work. Point out errors and "
            "unstated assumptions directly. Use LaTeX for maths."
        ),
        "cli": "codex_cli",
        "cli_model": None,
        "provider": "deepseek",
        "model": "deepseek-v4-pro",
        "color": "amber",
        "max_output_tokens": 16000,
        "reasoning_effort": "low",
    },
]

DEMO_GOAL = (
    "Design a reinforcement learning framework for coordinating electric vehicle aggregators to provide grid services."
)

DEMO_CONTEXT = (
    "Synthetic demo project. A fictional research group is exploring how several EV aggregators could be "
    "coordinated with reinforcement learning to offer grid services such as frequency regulation. "
    "Nothing in this project is real research data."
)
