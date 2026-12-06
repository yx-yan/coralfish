"""Agent tools and the backend-enforced permission policy.

Agents only *propose* tool calls in their structured output. The engine runs every proposal through
`ToolPolicy.evaluate`, and `ToolExecutor.execute` refuses gated calls unless the caller passes
`approved=True`, which only the approval service does after a human approved that exact call.
Prompt text can never grant a permission.

In an in-place project (ADR 0011) writes land in the owner's own folder, so the human's `repo.write`
ceiling decides them: inside a delegated scope a write (or an overwrite) runs at once, otherwise it
waits for approval, and `off` refuses it. Secret-looking files (`.env`, keys...) are never read or
written by agents there.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Literal

from app.services.repo import RepoError, RepoView, denied
from app.services.workspace import PROTECTED_DIRS, Workspace, WorkspaceError


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk: Literal["low", "gated", "disabled"]


TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in (
        ToolSpec("workspace.read_file", "Read a text file from the project workspace (PDFs as extracted text).", "low"),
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
        ToolSpec("repo.list", "List a folder of the attached repository (read-only).", "low"),
        ToolSpec("repo.read_file", "Read a text file of the attached repository (read-only).", "low"),
        ToolSpec("repo.search", "Search the attached repository for a fixed string (read-only).", "low"),
        ToolSpec("shell.exec", "Run a shell command. Disabled in this version.", "disabled"),
    )
}


@dataclass
class PolicyDecision:
    action: Literal["allow", "approval", "deny"]
    reason: str
    overwrite: bool = False  # an allowed call may replace an existing file (in-place, delegated scope)


class ToolDenied(Exception):
    pass


class ApprovalRequired(Exception):
    pass


class ToolPolicy:
    def evaluate(
        self,
        tool: str,
        args: dict[str, Any],
        agent_tools: list[str],
        ws: Workspace,
        ceil: dict[str, dict[str, Any]] | None = None,
    ) -> PolicyDecision:
        spec = TOOLS.get(tool)
        if spec is None:
            return PolicyDecision("deny", f"Unknown tool '{tool}'.")
        if spec.risk == "disabled":
            return PolicyDecision("deny", f"'{tool}' is disabled in this version.")
        if tool not in agent_tools:
            return PolicyDecision("deny", f"This agent is not permitted to use '{tool}'.")
        if not isinstance(args, dict):
            return PolicyDecision("deny", "Tool arguments must be an object.")
        if tool in REPO_READ_TOOLS:
            return PolicyDecision("deny", "Repository tools are read requests: put them in 'reads', not 'tool_calls'.")
        path = args.get("path")
        try:
            target = ws.resolve(path)
        except WorkspaceError as e:
            return PolicyDecision("deny", str(e))
        rel = ws.rel(target)
        if ws.in_place:
            return self._in_place(tool, args, rel, target.exists(), ceil)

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

    @staticmethod
    def _in_place(
        tool: str, args: dict[str, Any], rel: str, exists: bool, ceil: dict[str, dict[str, Any]] | None
    ) -> PolicyDecision:
        if denied(rel):
            return PolicyDecision("deny", f"'{rel}' looks like a secret or git internals; agents never touch it.")
        if tool == "workspace.read_file":
            return PolicyDecision("allow", "Reading a file in the project folder.")
        if not isinstance(args.get("content"), str):
            return PolicyDecision("deny", "'content' must be a string.")
        entry = (ceil or {}).get("repo.write") or {"level": "ask", "scope": []}
        what = f"Overwrites '{rel}' in your folder" if exists else f"Creates '{rel}' in your folder"
        if entry["level"] == "off":
            return PolicyDecision("deny", "Writing files is switched off for this project (repo.write).")
        if entry["level"] == "delegate" and any(fnmatch.fnmatchcase(rel, p) for p in entry["scope"]):
            return PolicyDecision("allow", f"{what}: inside the delegated scope.", overwrite=True)
        return PolicyDecision("approval", f"{what}: outside the delegated scope {entry['scope']}.")


REPO_READ_TOOLS = ("repo.list", "repo.read_file", "repo.search")
REPO_READ_MAX_CHARS = 20_000
# Tables and logs are read from the top only: their head shows the columns, search finds the rows.
REPO_DATA_READ_MAX_CHARS = 6_000
DATA_SUFFIXES = frozenset({".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".log", ".txt"})


def run_repo_read(
    tool: str,
    args: dict[str, Any],
    agent_tools: list[str],
    repo: RepoView | None,
    allow: Callable[[str], bool] | None = None,
) -> str:
    """Run one read-only repository request. Raises ToolDenied with the reason when it is refused.
    `allow` is the task's read permission (see `app.permissions.path_checker`); None means no
    filtering, which only callers outside a task use."""
    if tool not in REPO_READ_TOOLS:
        raise ToolDenied(f"'{tool}' is not a repository read tool.")
    if repo is None:
        raise ToolDenied("No repository is attached to this project.")
    if tool not in agent_tools:
        raise ToolDenied(f"This agent is not permitted to use '{tool}'.")
    if not isinstance(args, dict):
        raise ToolDenied("Tool arguments must be an object.")
    try:
        if tool == "repo.list":
            entries, truncated = repo.list(str(args.get("path") or ""), allow=allow)
            lines = [f"{e.path}/" if e.type == "dir" else f"{e.path} ({e.size} bytes)" for e in entries]
            return "\n".join(lines) + ("\n[more entries not shown]" if truncated else "") or "(empty)"
        if tool == "repo.read_file":
            path = str(args.get("path") or "")
            data = PurePosixPath(path).suffix.lower() in DATA_SUFFIXES
            cap = REPO_DATA_READ_MAX_CHARS if data else REPO_READ_MAX_CHARS
            text, truncated = repo.read_text(path, max_bytes=cap, allow=allow)
            if not truncated:
                return text
            if data:
                size = repo.resolve(path).stat().st_size
                return text + (
                    f"\n[data file: showing the first {cap:,} of {size:,} bytes; use repo.search with a "
                    "path_glob for the rows you need]"
                )
            return text + f"\n[truncated at {cap:,} bytes]"
        hits, truncated = repo.search(str(args.get("query") or ""), str(args.get("path_glob") or ""), allow=allow)
        return "\n".join(hits) + ("\n[more matches not shown]" if truncated else "") or "(no matches)"
    except RepoError as e:
        raise ToolDenied(str(e)) from e


class ToolExecutor:
    def __init__(self, policy: ToolPolicy | None = None):
        self.policy = policy or ToolPolicy()

    def execute(
        self,
        tool: str,
        args: dict[str, Any],
        agent_tools: list[str],
        ws: Workspace,
        *,
        approved: bool = False,
        ceil: dict[str, dict[str, Any]] | None = None,
    ) -> str:
        decision = self.policy.evaluate(tool, args, agent_tools, ws, ceil)
        if decision.action == "deny":
            raise ToolDenied(decision.reason)
        if decision.action == "approval" and not approved:
            raise ApprovalRequired(decision.reason)
        if tool == "workspace.read_file":
            text, truncated = ws.read_text(args["path"], max_bytes=50_000)
            return text + ("\n[truncated]" if truncated else "")
        # An approved call may replace an existing file; an automatic one only inside a delegated scope.
        overwrite = approved or decision.overwrite
        rel = ws.write_text(args["path"], args["content"], overwrite=overwrite)
        return f"Wrote {rel}"
