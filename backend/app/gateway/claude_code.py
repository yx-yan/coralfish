"""Claude Code CLI adapter (`claude -p`, stream-json).

Verified on this machine with Claude Code 2.1.335 and a claude.ai subscription login (2026-12-04):
`system/init` carries `apiKeySource` ("none" for a subscription login), `rate_limit_event` carries the
plan windows and the extra-usage (overage) state, `stream_event` carries text deltas and `result`
carries the final text and usage.

The CLI runs as a plain model: `--system-prompt` replaces Claude Code's own prompt, `--tools ""`
removes every built-in tool, `--safe-mode` skips the user's CLAUDE.md, hooks, plugins and MCP servers,
and the working directory is an empty temporary folder. ResearchOS keeps its own tool gate.

A coding task (ADR 0008 step 5) runs in its worktree with `--restricted` and only the file tools
(`CODING_TOOLS`): no Bash, no web tools, file tools confined to the worktree (symbolic links that lead
out included), and writes to settings and git files denied because nobody can approve a prompt. Real
tests: `docs/provider-compatibility.md`, "Claude Code as a coding agent". It cannot run commands, so
ResearchOS runs the task's test commands afterwards (`tests.run`).
"""

from __future__ import annotations

import json
from typing import Any

from app.gateway.base import AuthInfo, CLIAdapter, RunState, auth_words, quota_words
from app.gateway.process import run_capture
from app.providers.base import GatewayBlocked, ModelRequest, ProviderError, StreamEvent, Usage

# Extra-usage states that cannot produce a charge beyond the plan. Anything else needs consent.
SAFE_OVERAGE = {"rejected", "disabled"}
CODING_TOOLS = "Read,Edit,Write,Glob,Grep"
EFFORT = {"low": "low", "high": "high", "max": "max"}


class ClaudeCodeAdapter(CLIAdapter):
    id = "claude_code"
    label = "Claude Code CLI"
    binary = "claude"
    web_app = "Claude (claude.ai)"
    probe_model = "haiku"
    supports_coding = True

    async def detect_auth(self, path: str) -> AuthInfo:
        rc, out = await run_capture([path, "auth", "status"])
        try:
            data = json.loads(out[out.index("{") : out.rindex("}") + 1])
        except ValueError:
            return AuthInfo(None, None, "unknown", f"Could not read `claude auth status` (exit {rc}).")
        logged_in = bool(data.get("loggedIn"))
        method = data.get("authMethod")
        provider = data.get("apiProvider")
        if not logged_in:
            return AuthInfo(
                False, method, "unknown", "Not signed in. Run `claude` and sign in with your Claude account."
            )
        if method == "claude.ai" and provider in (None, "firstParty"):
            return AuthInfo(True, method, "subscription", "Signed in with a Claude subscription.")
        return AuthInfo(True, method, "api", f"Signed in with '{method}' via '{provider}', which is billed per token.")

    def build(self, path: str, request: ModelRequest, workdir: str) -> tuple[list[str], str, dict[str, str]]:
        argv = [path, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
        if request.coding is None:
            argv += ["--tools", "", "--safe-mode", "--strict-mcp-config", "--permission-prompts", "none"]
            argv += ["--no-session-persistence", "--system-prompt", request.system]
        else:
            argv += coding_args(request.system)
        if request.model:
            argv += ["--model", request.model]
        if request.reasoning_effort in EFFORT:
            argv += ["--effort", EFFORT[request.reasoning_effort]]
        return argv, _transcript(request), {}

    def handle(self, ev: dict[str, Any], run: RunState) -> list[StreamEvent]:
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            run.session_id = ev.get("session_id")
            run.model = ev.get("model")
            source = ev.get("apiKeySource")
            if source != "none":
                raise GatewayBlocked(
                    "billing",
                    f"Claude Code reported apiKeySource={source!r}: this run would be billed per token, not "
                    "through your subscription. Stopped. Remove the API key from Claude Code's environment "
                    "and settings, then verify the adapter again.",
                )
            return []
        if t == "rate_limit_event":
            info = ev.get("rate_limit_info") or {}
            self.gw.record_quota(self.id, info)
            check_rate_limit(info, acknowledged=self.gw.extra_usage_acknowledged(self.id))
            return []
        if t == "stream_event":
            e = ev.get("event") or {}
            if e.get("type") == "content_block_delta":
                d = e.get("delta") or {}
                if d.get("type") == "text_delta" and d.get("text"):
                    run.streamed_text = True
                    return [StreamEvent("delta", text=d["text"])]
                if d.get("type") in ("thinking_delta", "signature_delta"):
                    return [StreamEvent("thinking")]
            return []
        if t == "assistant":
            for block in (ev.get("message") or {}).get("content") or []:
                if block.get("type") == "text" and not run.streamed_text:
                    run.text_parts.append(block.get("text", ""))
            return [StreamEvent("thinking")]
        if t == "result":
            run.result = ev
            run.session_id = ev.get("session_id") or run.session_id
            run.usage = _usage(ev.get("usage"))
            if not ev.get("is_error") and isinstance(ev.get("result"), str):
                run.final_text = ev["result"]
            return []
        return []

    def finish(self, run: RunState, returncode: int, stderr: str) -> None:
        r = run.result
        if r is None:
            msg = stderr or f"Claude Code exited with code {returncode} and no result."
            raise classify(msg, run.usage, retryable=True)
        if r.get("is_error") or r.get("subtype") != "success":
            detail = r.get("result") if isinstance(r.get("result"), str) else ""
            status = r.get("api_error_status")
            msg = f"Claude Code returned an error ({r.get('subtype')}{f', HTTP {status}' if status else ''}): {detail}"
            if status == 429:
                raise GatewayBlocked("quota", msg, usage=run.usage)
            raise classify(f"{msg} {stderr}", run.usage, retryable=status is None or status >= 500)


def coding_args(system: str) -> list[str]:
    """Flags for a coding run in the task's worktree (the process's working directory). Claude Code's own
    coding prompt stays; ResearchOS's rules are appended. Never `--dangerously-skip-permissions` or
    `bypassPermissions`: `acceptEdits` accepts edits inside the working directory only."""
    return [
        "--restricted",
        "--tools",
        CODING_TOOLS,
        "--safe-mode",
        "--strict-mcp-config",
        "--permission-mode",
        "acceptEdits",
        "--permission-prompts",
        "none",
        "--no-session-persistence",
        "--append-system-prompt",
        system,
    ]


def check_rate_limit(info: dict[str, Any], *, acknowledged: bool) -> None:
    """Raise GatewayBlocked when a run is (or could start) using paid extra usage, or the plan is exhausted."""
    if info.get("isUsingOverage"):
        raise GatewayBlocked(
            "billing",
            "Claude reports that this account is now using extra (paid) usage. Stopped to avoid extra charges. "
            "Wait for the plan window to reset, or turn extra usage off at claude.ai.",
        )
    if info.get("status") == "rejected":
        raise GatewayBlocked(
            "quota",
            f"Claude plan limit reached ({info.get('rateLimitType') or 'unknown window'}).",
            resets_at=info.get("resetsAt"),
        )
    overage = info.get("overageStatus")
    if overage not in SAFE_OVERAGE and not acknowledged:
        raise GatewayBlocked(
            "billing",
            f"Claude extra usage status is {overage!r}: once the plan limit is reached, calls could be billed "
            "as extra usage. Turn extra usage off at claude.ai, or confirm in Settings that ResearchOS may "
            "keep running (it still stops as soon as extra usage is actually being used).",
        )


def classify(message: str, usage: Usage | None, *, retryable: bool) -> ProviderError:
    if quota_words(message):
        return GatewayBlocked("quota", message, usage=usage)
    if auth_words(message):
        return GatewayBlocked("auth", message + " Sign in again with the vendor's own CLI.", usage=usage)
    return ProviderError(message, retryable=retryable, usage=usage)


def _usage(u: dict[str, Any] | None) -> Usage | None:
    if not u:
        return None
    try:
        tin = int(u.get("input_tokens") or 0)
        tin += int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
        return Usage(tin, int(u.get("output_tokens") or 0))
    except (TypeError, ValueError):
        return None


def _transcript(request: ModelRequest) -> str:
    """ResearchOS sends one user turn per call; earlier turns (if any) are inlined as a transcript."""
    if len(request.messages) == 1:
        return request.messages[0].content
    return "\n\n".join(f"[{m.role}]\n{m.content}" for m in request.messages)
