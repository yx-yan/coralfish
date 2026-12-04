"""Default team. Roles are orchestration concepts; provider and model are plain, editable settings.

All three default to DeepSeek (one key, low cost). Any agent can be switched to OpenAI, Anthropic,
Gemini or another OpenAI-compatible endpoint on the Agents page.
"""

from __future__ import annotations

from typing import Any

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
