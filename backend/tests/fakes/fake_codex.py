"""Stand-in for the `codex` CLI: same argv and `exec --json` event shapes as Codex CLI 0.174.0.

`exec` reads the prompt from stdin. As a coding agent (`-C <worktree>`) it writes the files given in
FAKE_CODEX_EDITS (JSON: {relative path: content}, relative to its working folder) before answering,
the way the real CLI edits files inside its sandbox. Each run appends its argv, working folder and
the presence of API keys to FAKE_CLI_LOG (if set).
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from replies import purpose_of, reply_for  # noqa: E402

args = sys.argv[1:]


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


if args == ["--version"]:
    print("codex-cli 0.174.0")
    sys.exit(0)
if args[:2] == ["login", "status"]:
    print("Logged in using ChatGPT")
    sys.exit(0)

prompt = sys.stdin.read()
cwd = args[args.index("-C") + 1] if "-C" in args else os.getcwd()
log = os.environ.get("FAKE_CLI_LOG")
if log:
    with open(log, "a") as f:
        f.write(
            json.dumps(
                {
                    "cli": "codex",
                    "argv": args,
                    "cwd": os.getcwd(),
                    "prompt": prompt,
                    "openai_key": "OPENAI_API_KEY" in os.environ,
                }
            )
            + "\n"
        )

emit({"type": "thread.started", "thread_id": f"thread-{os.getpid()}"})
emit({"type": "turn.started"})
if "-C" in args:
    for rel, content in json.loads(os.environ.get("FAKE_CODEX_EDITS", "{}")).items():
        path = os.path.join(cwd, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
        emit({"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": path}]}})
text = "PONG" if "PONG" in prompt else reply_for(purpose_of(prompt), "codex")
emit({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
emit({"type": "turn.completed", "usage": {"input_tokens": 1200, "cached_input_tokens": 1000, "output_tokens": 80}})
