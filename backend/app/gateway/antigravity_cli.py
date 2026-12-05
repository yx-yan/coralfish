"""Google Antigravity CLI adapter (`agy`, stream-json in and out).

Antigravity CLI replaced Gemini CLI for Google AI Pro/Ultra (Google One) and free users on
2026-06-18. Its terms explicitly allow "calling it as a tool or subagent from another harness" and
"using the Antigravity CLI in headless mode", and forbid using its credentials in other software or
"repurposing the Antigravity harness to act as a raw model proxy". So Coralfish runs the unmodified
harness as a *subagent*: its own system prompt stays, and Coralfish's instructions travel in the
user message.

Verified with agy 1.5.24 on 2026-12-04 (see docs/provider-compatibility.md). Findings that shape this
adapter:

- `-p` takes the prompt as an argument and does not read stdin, so the prompt is sent as one
  `{"event": "user", ...}` line with `--input-format stream-json` (requires stream-json output).
- Headless mode did NOT refuse tools by default: a test run wrote a file and ran `touch` outside its
  folder, even with `--sandbox`. `toolPermission: "strict"` makes every tool action need approval,
  which headless mode cannot get, so all tools are denied. A denied tool ends the turn with an empty
  answer, reported here as a failed call.
- `useG1Credits: false` (a real key: `--settings` rejects unknown keys) forbids paid AI credits after
  the plan quota runs out. Both settings are passed per run and never saved.
- Events: init {conversation_id}, step_update {step_type, state, text_delta, usage}, result {status,
  response, usage}. Plan usage comes from `agy usage`.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.gateway.base import AuthInfo, CLIAdapter, RunState
from app.gateway.claude_code import classify
from app.gateway.process import ProcessError, run_capture
from app.providers.base import ModelRequest, ProviderError, StreamEvent, Usage

# Passed with every run. Never saved to the user's settings.
RUN_SETTINGS = {"useG1Credits": False, "toolPermission": "strict"}
EFFORT = {"low": "low", "high": "high", "max": "max"}
USAGE_FAMILY = "Gemini Models"
WINDOW_NAMES = {"Five Hour Limit Remaining": "five_hour", "Weekly Limit Remaining": "weekly"}


class AntigravityCLIAdapter(CLIAdapter):
    id = "antigravity_cli"
    label = "Google Antigravity CLI"
    binary = "agy"
    web_app = "Gemini (gemini.google.com)"

    async def detect_auth(self, path: str) -> AuthInfo:
        try:
            rc, out = await run_capture([path, "usage"], timeout_s=30)
        except ProcessError as e:
            return AuthInfo(None, None, "unknown", f"`agy usage` failed: {e}")
        if rc != 0:
            if "auth" in out.lower() or "sign in" in out.lower() or "login" in out.lower():
                return AuthInfo(
                    False, None, "unknown", "Not signed in. Run `agy` and sign in with your Google account."
                )
            return AuthInfo(None, None, "unknown", f"Could not read `agy usage` (exit {rc}).")
        info = parse_usage(out)
        if info is None:
            return AuthInfo(True, "google", "unknown", "Signed in, but the plan usage could not be read.")
        self.gw.record_quota(self.id, info)
        return AuthInfo(
            True, "google", "subscription", "Signed in with a Google account; plan quota read from `agy usage`."
        )

    def build(self, path: str, request: ModelRequest, workdir: str) -> tuple[list[str], str, dict[str, str]]:
        argv = [
            path,
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--settings",
            json.dumps(RUN_SETTINGS),
            "--sandbox",
        ]
        if request.model:
            argv += ["--model", request.model]
        if request.reasoning_effort in EFFORT:
            argv += ["--effort", EFFORT[request.reasoning_effort]]
        prompt = "\n\n".join(m.content for m in request.messages)
        content = (
            "You are working as a subagent for Coralfish, a local multi-agent workspace. Answer directly in text; "
            "do not use tools (they are disabled and a tool call ends your turn without an answer).\n\n"
            f"<instructions>\n{request.system}\n</instructions>\n\n{prompt}"
        )
        stdin = json.dumps({"event": "user", "message": {"content": content}}) + "\n"
        return argv, stdin, {}

    def handle(self, ev: dict[str, Any], run: RunState) -> list[StreamEvent]:
        kind = ev.get("event")
        if kind == "init":
            run.session_id = ev.get("conversation_id") or run.session_id
            return []
        if kind == "step_update":
            su = ev.get("step_update") or {}
            run.session_id = su.get("conversation_id") or run.session_id
            if su.get("step_type") == "agent_response":
                text = su.get("text_delta") or ""
                if text:
                    run.streamed_text = True
                    return [StreamEvent("delta", text=text)]
                return [StreamEvent("thinking")]
            if su.get("step_type") == "tool":
                info = su.get("tool_info") or {}
                if info.get("name"):
                    run.text_parts.append(f"[tool requested: {info['name']}]")
                return [StreamEvent("thinking")]
            return []
        if kind == "result":
            r = ev.get("result") or {}
            run.result = r
            run.session_id = r.get("conversation_id") or run.session_id
            u = r.get("usage") or {}
            try:
                run.usage = Usage(
                    int(u.get("input_tokens") or 0) + int(u.get("cache_read_tokens") or 0),
                    int(u.get("output_tokens") or 0) + int(u.get("thinking_tokens") or 0),
                )
            except (TypeError, ValueError):
                run.usage = None
            if r.get("status") == "SUCCESS":
                run.final_text = r.get("response") or ""
            else:
                run.error = str(r.get("error") or f"status {r.get('status')}")
            return []
        return []

    def finish(self, run: RunState, returncode: int, stderr: str) -> None:
        if run.error or returncode != 0 or run.result is None:
            msg = run.error or stderr or f"Antigravity CLI exited with code {returncode} and no result."
            raise classify(f"Antigravity CLI: {msg}", run.usage, retryable=True)
        if not (run.final_text or "").strip():
            tools = ", ".join(t for t in run.text_parts if t.startswith("[tool")) or "a tool"
            raise ProviderError(
                f"Antigravity tried to use {tools}, which Coralfish does not allow, and ended without an answer.",
                retryable=True,
                usage=run.usage,
            )
        run.text_parts = []

    async def after_run(self, path: str) -> None:
        """Refresh the plan state after each call, so an exhausted quota pauses the next one."""
        try:
            rc, out = await run_capture([path, "usage"], timeout_s=30)
        except ProcessError:
            return
        info = parse_usage(out) if rc == 0 else None
        if info is not None:
            self.gw.record_quota(self.id, info)


def parse_usage(text: str) -> dict[str, Any] | None:
    """Turn `agy usage` (tab-separated: family, window, remaining %, reset time) into the gateway's
    plan-state shape. Only the Gemini model family counts, since Coralfish agents use Gemini models."""
    windows: dict[str, dict[str, Any]] = {}
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 4 or parts[0] != USAGE_FAMILY or parts[1] not in WINDOW_NAMES:
            continue
        try:
            remaining = float(parts[2].rstrip("%")) / 100
        except ValueError:
            continue
        resets = _epoch(parts[3])
        windows[WINDOW_NAMES[parts[1]]] = {
            "utilization": round(1 - remaining, 4),
            "resetsAt": resets,
            "status": "rejected" if remaining <= 0 else "allowed",
        }
    if not windows:
        return None
    exhausted = [(k, w) for k, w in windows.items() if w["status"] == "rejected"]
    first = exhausted[0] if exhausted else None
    return {
        "status": "rejected" if first else "allowed",
        "resetsAt": first[1]["resetsAt"] if first else None,
        "rateLimitType": first[0] if first else None,
        # Paid AI credits are switched off for every Coralfish run (useG1Credits=false).
        "overageStatus": "disabled",
        "isUsingOverage": False,
        "unifiedWindows": windows,
    }


def _epoch(value: str) -> int | None:
    try:
        ts = int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None
    return ts if ts > 86_400 else None  # 1970-01-01 means "no window"
