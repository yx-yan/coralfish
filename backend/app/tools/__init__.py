"""Agent tools and the backend-enforced permission policy.

Agents only *propose* tool calls in their structured output. The engine runs every proposal through
`ToolPolicy.evaluate`, and `ToolExecutor.execute` refuses gated calls unless the caller passes
`approved=True`, which only the approval service does after a human approved that exact call.
Prompt text can never grant a permission.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.services.workspace import PROTECTED_DIRS, Workspace, WorkspaceError


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk: Literal["low", "gated", "disabled"]


TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in (
        ToolSpec("workspace.read_file", "Read a text file from the project workspace.", "low"),
        ToolSpec(
            "workspace.write_note",
            "Create a new draft note. Overwriting a file or writing to documents/ needs approval.",
            "low",
        ),
        ToolSpec(
            "workspace.write_file",
            "Create or overwrite a formal project file. Always needs human approval.",
            "gated",
        ),
        ToolSpec("shell.exec", "Run a shell command. Disabled in this version.", "disabled"),
    )
}


@dataclass
class PolicyDecision:
    action: Literal["allow", "approval", "deny"]
    reason: str


class ToolDenied(Exception):
    pass


class ApprovalRequired(Exception):
    pass


class ToolPolicy:
    def evaluate(self, tool: str, args: dict[str, Any], agent_tools: list[str], ws: Workspace) -> PolicyDecision:
        spec = TOOLS.get(tool)
        if spec is None:
            return PolicyDecision("deny", f"Unknown tool '{tool}'.")
        if spec.risk == "disabled":
            return PolicyDecision("deny", f"'{tool}' is disabled in this version.")
        if tool not in agent_tools:
            return PolicyDecision("deny", f"This agent is not permitted to use '{tool}'.")
        if not isinstance(args, dict):
            return PolicyDecision("deny", "Tool arguments must be an object.")
        path = args.get("path")
        try:
            target = ws.resolve(path)
        except WorkspaceError as e:
            return PolicyDecision("deny", str(e))
        rel = ws.rel(target)

        if tool == "workspace.read_file":
            return PolicyDecision("allow", "Reading an authorised workspace file.")
        if not isinstance(args.get("content"), str):
            return PolicyDecision("deny", "'content' must be a string.")
        if tool == "workspace.write_note":
            if ws.top_dir(rel) in PROTECTED_DIRS:
                return PolicyDecision("approval", f"'{rel}' is in a protected folder (formal documents).")
            if target.exists():
                return PolicyDecision("approval", f"'{rel}' already exists and would be overwritten.")
            return PolicyDecision("allow", "Creating a new draft note.")
        # workspace.write_file
        if target.exists():
            return PolicyDecision("approval", f"Overwrites the existing file '{rel}'.")
        return PolicyDecision("approval", f"Writes the formal file '{rel}'.")


class ToolExecutor:
    def __init__(self, policy: ToolPolicy | None = None):
        self.policy = policy or ToolPolicy()

    def execute(
        self, tool: str, args: dict[str, Any], agent_tools: list[str], ws: Workspace, *, approved: bool = False
    ) -> str:
        decision = self.policy.evaluate(tool, args, agent_tools, ws)
        if decision.action == "deny":
            raise ToolDenied(decision.reason)
        if decision.action == "approval" and not approved:
            raise ApprovalRequired(decision.reason)
        if tool == "workspace.read_file":
            text, truncated = ws.read_text(args["path"], max_bytes=50_000)
            return text + ("\n[truncated]" if truncated else "")
        overwrite = approved  # an approved call may replace an existing file; an auto call never does
        rel = ws.write_text(args["path"], args["content"], overwrite=overwrite)
        return f"Wrote {rel}"
