"""Google Gemini CLI adapter (`gemini --output-format stream-json`).

DISABLED by the compliance table (see compliance.py and docs/provider-compatibility.md): Google's terms
do not confirm that a personal app may start the Gemini CLI under its OAuth login. The adapter is
kept, unit-tested against recorded event shapes, so it can be enabled by a reviewed change if Google
documents the use case. Not verified on this machine (Gemini CLI not installed on 2026-12-04).

Events (JSON Lines): init {session_id, model}, message {role, content, delta}, tool_use, tool_result,
error {severity, message}, result {status, stats, error}. Exit codes: 0 ok, 1 failure, 42 input
error, 53 turn limit. The system prompt is passed through GEMINI_SYSTEM_MD as a file.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from app.gateway.base import AuthInfo, CLIAdapter, RunState
from app.gateway.claude_code import classify
from app.providers.base import ModelRequest, StreamEvent, Usage

SUBSCRIPTION_AUTH = {"oauth-personal", "login_with_google"}
API_AUTH = {"gemini-api-key", "vertex-ai", "use_gemini", "use_vertex_ai"}


class GeminiCLIAdapter(CLIAdapter):
    id = "gemini_cli"
    label = "Google Gemini CLI"
    binary = "gemini"
    web_app = "Gemini (gemini.google.com)"

    def __init__(self, gateway, binary: str | None = None, settings_path: Path | None = None):
        super().__init__(gateway, binary)
        self.settings_path = settings_path or Path.home() / ".gemini" / "settings.json"

    async def detect_auth(self, path: str) -> AuthInfo:
        # Only the selected auth *type* is read from the CLI's settings file. Credentials are never read.
        return read_selected_auth(self.settings_path)

    def build(self, path: str, request: ModelRequest, workdir: str) -> tuple[list[str], str, dict[str, str]]:
        system_file = Path(workdir) / ".system.md"
        system_file.write_text(request.system)
        argv = [path, "--output-format", "stream-json", "--approval-mode", "plan"]
        if request.model:
            argv += ["-m", request.model]
        prompt = "\n\n".join(m.content for m in request.messages)
        return argv, prompt, {"GEMINI_SYSTEM_MD": str(system_file)}

    def handle(self, ev: dict[str, Any], run: RunState) -> list[StreamEvent]:
        t = ev.get("type")
        if t == "init":
            run.session_id = ev.get("session_id")
            run.model = ev.get("model")
            return []
        if t == "message" and ev.get("role") == "assistant":
            text = ev.get("content") or ""
            if ev.get("delta"):
                run.streamed_text = True
                return [StreamEvent("delta", text=text)] if text else []
            run.text_parts.append(text)
            return []
        if t == "error":
            if (ev.get("severity") or "error") == "error":
                run.error = str(ev.get("message") or "error")
            return [StreamEvent("thinking")]
        if t == "result":
            run.result = ev
            stats = ev.get("stats") or {}
            if "input_tokens" in stats or "output_tokens" in stats:
                try:
                    run.usage = Usage(int(stats.get("input_tokens") or 0), int(stats.get("output_tokens") or 0))
                except (TypeError, ValueError):
                    run.usage = None
            if ev.get("status") not in (None, "success"):
                err = ev.get("error") or {}
                run.error = str(err.get("message") if isinstance(err, dict) else err) or "Gemini CLI failed"
            return []
        if t in ("tool_use", "tool_result"):
            return [StreamEvent("thinking")]
        return []

    def finish(self, run: RunState, returncode: int, stderr: str) -> None:
        if run.error or returncode != 0:
            msg = run.error or stderr or f"Gemini CLI exited with code {returncode}."
            raise classify(f"Gemini CLI: {msg}", run.usage, retryable=returncode not in (42, 53))


def read_selected_auth(settings_path: Path) -> AuthInfo:
    env_key = any(os.environ.get(k) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"))
    try:
        raw = settings_path.read_text()
        data = json.loads(raw) if raw.strip() else {}
    except FileNotFoundError:
        return AuthInfo(None, None, "unknown", "No Gemini CLI settings found; sign-in state unknown.")
    except (OSError, json.JSONDecodeError):
        return AuthInfo(None, None, "unknown", "Could not read the Gemini CLI settings file; sign-in state unknown.")
    selected = ((data.get("security") or {}).get("auth") or {}).get("selectedType") or data.get("selectedAuthType")
    if selected in SUBSCRIPTION_AUTH:
        note = " (an API key is also set in the environment; ResearchOS removes it before starting the CLI)"
        return AuthInfo(None, selected, "subscription", "Google account login selected" + (note if env_key else ""))
    if selected in API_AUTH:
        return AuthInfo(True, selected, "api", f"Auth type '{selected}' is billed through the Gemini API or Vertex AI.")
    return AuthInfo(None, selected, "unknown", "No Gemini CLI auth type selected; sign-in state unknown.")
