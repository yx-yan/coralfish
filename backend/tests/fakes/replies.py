"""Canned, schema-valid replies for each orchestration purpose (shared by the fake CLI and tests)."""

from __future__ import annotations

import json
import re

_PURPOSE = re.compile(r"JSON schema for this reply \((\w+)\)")


def purpose_of(system: str) -> str:
    m = _PURPOSE.search(system)
    return m.group(1) if m else "chat"


def _block(obj: dict) -> str:
    return "\n\n```json\n" + json.dumps(obj) + "\n```"


def reply_for(purpose: str, tag: str = "fake") -> str:
    if purpose == "plan":
        return "Plan: survey, then design." + _block(
            {
                "summary": "two steps",
                "tasks": [
                    {
                        "key": "T1",
                        "title": "Survey approaches",
                        "description": "List candidate methods.",
                        "assignee": "researcher",
                        "priority": "high",
                        "depends_on": [],
                        "acceptance_criteria": ["at least two methods"],
                    },
                    {
                        "key": "T2",
                        "title": "Design the framework",
                        "description": "Use T1's survey.",
                        "assignee": "engineer",
                        "priority": "medium",
                        "depends_on": ["T1"],
                        "acceptance_criteria": ["one design"],
                    },
                ],
            }
        )
    if purpose == "code_task":
        return f"Changed the code ({tag})." + _block(
            {"summary": f"code by {tag}", "findings": [], "open_questions": [], "tests_run": []}
        )
    if purpose == "execute_task":
        return f"Task result from {tag}." + _block(
            {"summary": f"done by {tag}", "findings": [], "open_questions": [], "tool_calls": []}
        )
    if purpose == "review":
        return "Looks consistent." + _block({"verdict": "accept", "issues": []})
    if purpose == "synthesize":
        return "Recommend the design." + _block(
            {
                "title": "Adopt the design",
                "proposed_action": "Proceed with the T2 design",
                "reason": "It uses the survey",
                "alternatives": ["Do nothing"],
                "expected_outcome": "A first prototype",
                "risk": "Unverified assumptions",
                "risk_level": "low",
                "estimated_cost": "none",
            }
        )
    if purpose == "report":
        return "# Report\n\nAll done." + _block({"summary": "report"})
    return f"Hello from {tag}." + _block({"handoff": None, "handoff_message": ""})
