"""OpenAI Codex CLI adapter (`codex exec --json`).

Verified with Codex CLI 0.174.0 and a ChatGPT login on 2026-12-04: the event shapes below were
recorded from a real `codex exec --json` run. The gateway still enables it only after a probe passes
on the machine it runs on.

Events (JSON Lines): thread.started {thread_id}, turn.started, item.started/updated/completed {item},
turn.completed {usage}, turn.failed {error}, error {message}. The answer is the last completed
`agent_message` item. Codex has no documented system-prompt flag for exec, so the system prompt is
sent at the top of stdin. The sandbox is read-only in an empty temporary folder.

Coding tasks (ADR 0008 step 3) run in a git worktree under a custom permission profile passed with
`-c`, because the built-in `workspace-write` sandbox does not confine reads (real test 2026-12-04,
`docs/provider-compatibility.md`): reads are denied outside the worktree, `:minimal` system paths and
the repository's interpreter; writes only in the worktree and a private temp folder; no network;
`approval_policy="never"` so a refused command is never escalated. `--sandbox` is never passed with
the profile, because it would replace it. Commands inside the sandbox get only the environment set
here (`shell_environment_policy`), not ResearchOS's.
"""

from __future__ import annotations

from typing import Any

from app.gateway.base import AuthInfo, CLIAdapter, RunState
from app.gateway.claude_code import classify
from app.gateway.process import run_capture
from app.providers.base import CodingRun, ModelRequest, StreamEvent, Usage

EFFORT = {"low": "low", "high": "high", "max": "xhigh"}


class CodexCLIAdapter(CLIAdapter):
    id = "codex_cli"
    label = "OpenAI Codex CLI"
    binary = "codex"
    web_app = "ChatGPT (chatgpt.com)"

    async def detect_auth(self, path: str) -> AuthInfo:
        rc, out = await run_capture([path, "login", "status"])
        return parse_login_status(rc, out)

    supports_coding = True

    def build(self, path: str, request: ModelRequest, workdir: str) -> tuple[list[str], str, dict[str, str]]:
        # --ephemeral: no session files; --ignore-user-config: the user's config.toml (MCP servers,
        # approval reviewers, profiles) does not apply; auth still comes from the CLI's own login.
        argv = [path, "exec", "--json", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config"]
        if request.coding is None:
            argv += ["--sandbox", "read-only"]
        else:
            argv += ["-C", request.coding.worktree, *coding_profile_args(request.coding)]
        if request.model:
            argv += ["-m", request.model]
        if request.reasoning_effort in EFFORT:
            argv += ["-c", f'model_reasoning_effort="{EFFORT[request.reasoning_effort]}"']
        argv.append("-")  # read the prompt from stdin
        prompt = "\n\n".join(m.content for m in request.messages)
        stdin = f"<instructions>\n{request.system}\n</instructions>\n\n{prompt}"
        return argv, stdin, {}

    def handle(self, ev: dict[str, Any], run: RunState) -> list[StreamEvent]:
        t = ev.get("type")
        if t == "thread.started":
            run.session_id = ev.get("thread_id")
            return []
        if t in ("item.started", "item.updated", "item.completed"):
            item = ev.get("item") or {}
            if t == "item.completed" and item.get("type") == "agent_message":
                run.final_text = item.get("text") or ""
            return [StreamEvent("thinking")]
        if t == "turn.completed":
            u = ev.get("usage") or {}
            try:
                run.usage = Usage(int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0))
            except (TypeError, ValueError):
                run.usage = None
            return []
        if t == "turn.failed":
            run.error = str((ev.get("error") or {}).get("message") or "turn failed")
            return []
        if t == "error":
            run.error = str(ev.get("message") or "error")
            return []
        return []

    def finish(self, run: RunState, returncode: int, stderr: str) -> None:
        if run.error or returncode != 0 or run.final_text is None:
            msg = run.error or stderr or f"Codex exited with code {returncode} and no answer."
            raise classify(f"Codex CLI: {msg}", run.usage, retryable=True)


PROFILE = "researchos"


def toml_str(value: str) -> str:
    """A TOML basic string. Paths were validated by the engine; quotes and control characters are
    refused here as well, so a path can never break out of the -c value."""
    if any(ch in value for ch in '"\\\n\r\t') or "\x00" in value:
        raise ValueError(f"Unsafe character in sandbox path: {value!r}")
    return f'"{value}"'


def coding_profile_args(run: CodingRun) -> list[str]:
    fs = {":root": "deny", ":minimal": "read", ":tmpdir": "deny", ":slash_tmp": "deny"}
    for p in run.readable:
        fs[p] = "read"
    if run.private_tmp:
        fs[run.private_tmp] = "write"
    fs_toml = "{" + ", ".join(f"{toml_str(k)}={toml_str(v)}" for k, v in fs.items()) + "}"
    env = {"PATH": ":".join(run.path) or "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}
    if run.private_tmp:
        env |= {"HOME": run.private_tmp, "TMPDIR": run.private_tmp + "/", "MPLCONFIGDIR": run.private_tmp}
    if run.pythonpath:
        env["PYTHONPATH"] = ":".join(run.pythonpath)
    env_toml = "{" + ", ".join(f"{k}={toml_str(v)}" for k, v in env.items()) + "}"
    return [
        "-c",
        f'default_permissions="{PROFILE}"',
        "-c",
        f'permissions.{PROFILE}.extends=":workspace"',
        "-c",
        f"permissions.{PROFILE}.filesystem={fs_toml}",
        "-c",
        f"permissions.{PROFILE}.network={{enabled=false}}",
        "-c",
        'approval_policy="never"',
        "-c",
        'shell_environment_policy.inherit="none"',
        "-c",
        f"shell_environment_policy.set={env_toml}",
    ]


def parse_login_status(rc: int, out: str) -> AuthInfo:
    text = out.lower()
    if "not logged in" in text:
        return AuthInfo(False, None, "unknown", "Not signed in. Run `codex login` and choose Sign in with ChatGPT.")
    if "chatgpt" in text:
        return AuthInfo(True, "chatgpt", "subscription", "Signed in with ChatGPT.")
    if "api key" in text:
        return AuthInfo(True, "api_key", "api", "Signed in with an API key, which is billed per token.")
    return AuthInfo(None, None, "unknown", f"Could not read `codex login status` (exit {rc}).")
