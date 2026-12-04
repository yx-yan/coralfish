"""Text helpers: how much of one agent's work is passed to another, and output references."""

from __future__ import annotations

from typing import Any

from app.orchestration import prompts


def resolve_output_ref(call: dict[str, Any], visible: str) -> dict[str, Any]:
    """A tool call may write the reply's own markdown with content "@output" instead of repeating it."""
    args = dict(call.get("args") or {})
    if args.get("content") == prompts.OUTPUT_REF:
        args["content"] = visible
    return {**call, "args": args, "state": "proposed"}


# Context budgets (characters) for passing one agent's work to another. Short outputs are passed in
# full; only when the total exceeds the budget are the longest outputs cut, each to a fair share,
# with a visible marker so the reader knows the text was shortened by the platform.
REVIEW_CONTEXT_CHARS = 60_000
REPO_READS_CONTEXT_CHARS = 40_000  # repository read results shown in full (the latest rounds)
FULL_READ_ROUNDS = 2  # earlier rounds are summarised by the agent's own notes
READ_ROUNDS = 8  # read rounds per task before the agent must answer
DEPENDENCY_CONTEXT_CHARS = 24_000
SYNTHESIS_REVIEW_CHARS = 12_000
TRUNCATION_NOTE = (
    " A line starting with '[truncated by ResearchOS' means the platform shortened that text to fit "
    "your context; it is not a defect in the work."
)


def fit_sections(sections: list[tuple[str, str]], budget: int) -> str:
    """Join (header, body) pairs, giving each body a fair share of `budget` (water-filling)."""
    lengths = [len(body) for _, body in sections]
    allowance = [0] * len(sections)
    remaining = budget
    order = sorted(range(len(sections)), key=lambda i: lengths[i])
    for pos, i in enumerate(order):
        share = remaining // (len(order) - pos)
        allowance[i] = min(lengths[i], share)
        remaining -= allowance[i]
    out = []
    for (header, body), keep in zip(sections, allowance, strict=True):
        text = body
        if keep < len(body):
            text = body[:keep].rstrip() + f"\n[truncated by ResearchOS: showing {keep:,} of {len(body):,} characters]"
        out.append(f"{header}\n{text}" if header else text)
    return "\n\n".join(out)


def clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + " ..."
