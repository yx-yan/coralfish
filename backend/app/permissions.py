"""Permission ceiling and task grants (ADR 0008, step 2).

The human sets a ceiling per project: each capability is `off`, `ask` or `delegate`, with a scope
(path globs for repository capabilities). When the manager plans, it may request permissions for a
task. Code, never the prompt, decides each request:

- inside a `delegate` capability and its scope: granted (source "manager");
- on an `ask` capability, or outside the delegated scope: a pending approval for the human;
- on an `off` or unavailable capability: refused and logged.

At use time a grant is checked again. A delegated or default grant must still lie inside the
*current* ceiling, so lowering the ceiling takes effect at once. A grant the human approved may go
beyond the ceiling's scope (the human decided that case), but never past a capability set to `off`.

`repo.read`, `repo.write` (step 3: Codex in a worktree), `tests.run` and `experiment.run` (step 4:
named commands in a sandbox; their scope is command names) are usable. `experiment.run` at `ask` is
decided per run, not per task: the plan grants the command names and every job the agent requests
then waits for the human, with its exact arguments. The other capabilities are listed so the
ceiling can be prepared, and requests for them are refused as "not available yet".
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Literal

Level = Literal["off", "ask", "delegate"]
LEVELS: tuple[Level, ...] = ("off", "ask", "delegate")
MAX_SCOPE_ITEMS = 20
# Capabilities whose `ask` level is decided per use (each job), so the plan does not ask a second time.
PER_RUN = ("experiment.run",)


class PermissionConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Capability:
    name: str
    label: str
    available: bool  # usable in this version
    default_level: Level
    default_scope: tuple[str, ...]
    max_level: Level = "delegate"  # the highest level the code supports


CAPABILITIES: dict[str, Capability] = {
    c.name: c
    for c in (
        Capability("repo.read", "Read the attached repository", True, "delegate", ("**",)),
        Capability(
            "repo.write", "Write code (Codex or Claude Code); in an opened folder, every agent write", True, "ask", ()
        ),
        Capability("tests.run", "Run the named test commands in a sandbox", True, "delegate", ("*",)),
        Capability("experiment.run", "Run the named experiments in a sandbox", True, "ask", ("*",)),
        Capability("network", "Network access for commands", False, "off", (), max_level="off"),
    )
}


def catalogue() -> list[dict[str, Any]]:
    return [
        {
            "name": c.name,
            "label": c.label,
            "available": c.available,
            "levels": list(LEVELS[: LEVELS.index(c.max_level) + 1]),
            "default": {"level": c.default_level, "scope": list(c.default_scope)},
        }
        for c in CAPABILITIES.values()
    ]


# ---- ceiling --------------------------------------------------------------------------------------
def ceiling(stored: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The effective ceiling: defaults overlaid with what the human saved."""
    stored = stored or {}
    out = {}
    for name, c in CAPABILITIES.items():
        entry = stored.get(name) or {}
        level = entry.get("level", c.default_level)
        if level not in LEVELS or LEVELS.index(level) > LEVELS.index(c.max_level):
            level = c.max_level if level in LEVELS else c.default_level
        scope = entry.get("scope", list(c.default_scope))
        out[name] = {"level": level, "scope": list(scope)}
    return out


def _check_glob(pattern: Any) -> str:
    if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > 200 or "\x00" in pattern:
        raise PermissionConfigError("Each scope entry must be a path pattern of 1-200 characters.")
    p = pattern.strip().replace("\\", "/")
    if p.startswith(("/", "~")) or ".." in PurePosixPath(p).parts:
        raise PermissionConfigError(f"Scope '{p}' must be relative to the repository, without '..'.")
    return p


def validate_ceiling(raw: Any) -> dict[str, dict[str, Any]]:
    """Validate a ceiling the human submitted. Unknown capabilities and levels above what the code
    supports (for example network above `off`) are refused, not silently lowered."""
    if not isinstance(raw, dict):
        raise PermissionConfigError("Permissions must be an object keyed by capability.")
    out: dict[str, dict[str, Any]] = {}
    for name, entry in raw.items():
        cap = CAPABILITIES.get(name)
        if cap is None:
            raise PermissionConfigError(f"Unknown capability '{name}'.")
        if not isinstance(entry, dict) or entry.get("level") not in LEVELS:
            raise PermissionConfigError(f"'{name}' needs a level: off, ask or delegate.")
        if LEVELS.index(entry["level"]) > LEVELS.index(cap.max_level):
            raise PermissionConfigError(f"'{name}' cannot be set above '{cap.max_level}'.")
        scope = entry.get("scope", list(cap.default_scope))
        if not isinstance(scope, list) or len(scope) > MAX_SCOPE_ITEMS:
            raise PermissionConfigError(f"'{name}' scope must be a list of at most {MAX_SCOPE_ITEMS} patterns.")
        out[name] = {"level": entry["level"], "scope": [_check_glob(p) for p in scope]}
    return out


# ---- grants ---------------------------------------------------------------------------------------
def covered(requested: list[str], allowed: list[str]) -> bool:
    """True when every requested pattern is matched, as a literal string, by an allowed pattern.
    Conservative: a pattern it cannot prove covered goes to the human."""
    return bool(requested) and all(any(fnmatch.fnmatchcase(r, a) for a in allowed) for r in requested)


def evaluate_request(ceil: dict[str, dict[str, Any]], capability: str, scope: list[str]) -> tuple[str, str]:
    """('grant' | 'ask' | 'refuse', reason) for a permission the manager requested for a task."""
    cap = CAPABILITIES.get(capability)
    if cap is None:
        return "refuse", f"Unknown capability '{capability}'."
    if not cap.available:
        return "refuse", f"'{capability}' is not available in this version."
    entry = ceil[capability]
    if entry["level"] == "off":
        return "refuse", f"'{capability}' is off for this project."
    if capability == "repo.write" and not scope:
        return "refuse", "repo.write needs explicit path patterns (for example src/model/**)."
    try:
        scope = [_check_glob(p) for p in scope] or list(entry["scope"])
    except PermissionConfigError as e:
        return "refuse", str(e)
    if entry["level"] == "ask":
        if capability in PER_RUN and covered(scope, entry["scope"]):
            return "grant", "Inside the ceiling; each run waits for your approval."
        return "ask", f"'{capability}' needs your approval for each task."
    if covered(scope, entry["scope"]):
        return "grant", "Inside the delegated scope."
    return "ask", f"Scope {scope} goes beyond the delegated scope {entry['scope']}."


def split_request(
    ceil: dict[str, dict[str, Any]], capability: str, scope: list[str]
) -> list[tuple[str, list[str], str]]:
    """Decide a request pattern by pattern: the part inside the delegated scope is granted, and only
    the rest goes to the human. Returns [(verdict, scope, reason)], at most one entry per verdict."""
    verdict, why = evaluate_request(ceil, capability, scope)
    if verdict != "ask" or ceil[capability]["level"] != "delegate" or not scope:
        return [(verdict, list(scope) or list(ceil.get(capability, {}).get("scope", [])), why)]
    allowed = ceil[capability]["scope"]
    inside = [p for p in scope if covered([p], allowed)]
    outside = [p for p in scope if p not in inside]
    out = []
    if inside:
        out.append(("grant", inside, "Inside the delegated scope."))
    out.append(("ask", outside, f"Beyond the delegated scope {allowed}."))
    return out


def default_grants(ceil: dict[str, dict[str, Any]], repo_attached: bool) -> list[dict[str, Any]]:
    """Grants every task gets without asking: repository reads within the ceiling, when delegated."""
    entry = ceil["repo.read"]
    if repo_attached and entry["level"] == "delegate" and entry["scope"]:
        return [{"capability": "repo.read", "scope": list(entry["scope"]), "status": "granted", "source": "default"}]
    return []


def path_checker(
    grants: list[dict[str, Any]] | None, ceil: dict[str, dict[str, Any]], capability: str
) -> Callable[[str], bool] | None:
    """A predicate for the paths a task may use with `capability` now, or None when it may use none.
    `grants is None` (a task planned before grants existed) means the default grants."""
    entry = ceil[capability]
    if entry["level"] == "off":
        return None
    if grants is None:
        grants = default_grants(ceil, True) if capability == "repo.read" else []
    live = [g for g in grants if g.get("capability") == capability and g.get("status") == "granted"]
    if not live:
        return None
    human = [p for g in live if g.get("source") == "human" for p in g.get("scope", [])]
    delegated = [p for g in live if g.get("source") != "human" for p in g.get("scope", [])]
    ceiling_scope = list(entry["scope"])

    def ok(path: str) -> bool:
        if any(fnmatch.fnmatchcase(path, p) for p in human):
            return True
        return any(fnmatch.fnmatchcase(path, p) for p in delegated) and any(
            fnmatch.fnmatchcase(path, p) for p in ceiling_scope
        )

    return ok


def describe(grants: list[dict[str, Any]] | None) -> str:
    if not grants:
        return "none"
    parts = []
    for g in grants:
        scope = ", ".join(g.get("scope") or []) or "-"
        parts.append(f"{g['capability']} ({scope}): {g['status']}")
    return "; ".join(parts)
