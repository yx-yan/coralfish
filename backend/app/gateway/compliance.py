"""What each vendor's own documentation says about driving its CLI from ResearchOS.

This table is code on purpose: enabling an adapter for a new use case is a reviewed change with a
source, not a runtime toggle. Details and quotes are in docs/provider-compatibility.md.

personal_local: the user runs ResearchOS on their own machine, for themselves, and it starts the
    vendor's unmodified CLI under the login the user created with that CLI.
shared: ResearchOS is exposed to anyone else (a team server, a hosted product, a public API).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Verdict = Literal["allowed", "unconfirmed", "not_allowed"]
CHECKED_ON = "2026-12-04"


@dataclass(frozen=True)
class Compliance:
    personal_local: Verdict
    shared: Verdict
    summary: str
    sources: list[str] = field(default_factory=list)


COMPLIANCE: dict[str, Compliance] = {
    "claude_code": Compliance(
        personal_local="allowed",
        shared="not_allowed",
        summary=(
            "Anthropic: subscription OAuth supports ordinary use of Claude Code, and the policy does not "
            "prevent an end user from signing in to the unmodified Claude Code binary with their own "
            "subscription. Developers may not route requests through Free/Pro/Max/Ultra credentials on "
            "behalf of their users or collect, store or intermediate Claude.ai credentials."
        ),
        sources=[
            "https://code.claude.com/docs/en/legal-and-compliance",
            "https://code.claude.com/docs/en/headless",
        ],
    ),
    "codex_cli": Compliance(
        personal_local="allowed",
        shared="not_allowed",
        summary=(
            "OpenAI: Codex supports signing in with ChatGPT for subscription access; codex exec reuses the "
            "saved CLI login, and ChatGPT-managed auth is described for trusted scripts and private runners. "
            "auth.json must be treated like a password (ResearchOS never reads it)."
        ),
        sources=[
            "https://developers.openai.com/codex/auth",
            "https://developers.openai.com/codex/noninteractive",
        ],
    ),
    "antigravity_cli": Compliance(
        personal_local="allowed",
        shared="not_allowed",
        summary=(
            "Google: the Antigravity terms explicitly allow running the unmodified harness through its "
            "supported interfaces, including calling it as a tool or subagent from another harness and "
            "using the CLI in headless mode. They forbid using Antigravity credentials in other software "
            "and repurposing the harness as a raw model proxy. ResearchOS runs it as a subagent (its own "
            "system prompt kept, instructions in the user message) and never touches its credentials."
        ),
        sources=[
            "https://antigravity.google/terms",
            "https://antigravity.google/docs/cli/headless",
            "https://antigravity.google/docs/plans",
        ],
    ),
    "gemini_cli": Compliance(
        personal_local="unconfirmed",
        shared="not_allowed",
        summary=(
            "Google: the Gemini CLI terms call accessing the services behind Gemini CLI from third-party "
            "software with Gemini CLI OAuth a violation, and do not say whether a personal app starting the "
            "official binary is covered. Gemini CLI was also replaced by Antigravity CLI for Google One "
            "subscribers on 2026-06-18. Disabled until Google documents this use; use Manual Chat instead."
        ),
        sources=[
            "https://geminicli.com/docs/resources/tos-privacy",
            "https://geminicli.com/docs/cli/headless",
        ],
    ),
}


def verdict(adapter_id: str, deployment: str) -> Verdict:
    c = COMPLIANCE.get(adapter_id)
    if c is None:
        return "unconfirmed"
    return c.personal_local if deployment == "personal" else c.shared
