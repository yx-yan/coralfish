"""Stand-in for the `claude` CLI: same argv and stream-json event shapes as Claude Code 2.1.335.

Behaviour is chosen with FAKE_CLI_SCENARIO: ok | api_key | overage_on | using_overage | rejected |
hang | crash | logged_out. Each run appends its argv to FAKE_CLI_LOG (if set) for assertions.
A coding run (`--restricted`) writes FAKE_CLAUDE_EDITS (JSON: {relative path: content}) into its working
folder before answering, as the real CLI's Edit and Write tools do.
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from replies import purpose_of, reply_for  # noqa: E402

scenario = os.environ.get("FAKE_CLI_SCENARIO", "ok")
args = sys.argv[1:]


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


if args == ["--version"]:
    print("2.1.335 (Claude Code)")
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    if scenario == "logged_out":
        print(json.dumps({"loggedIn": False}))
    elif scenario == "api_auth":
        print(json.dumps({"loggedIn": True, "authMethod": "console", "apiProvider": "firstParty"}))
    else:
        print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}))
    sys.exit(0)

prompt = sys.stdin.read()
log = os.environ.get("FAKE_CLI_LOG")
if log:
    with open(log, "a") as f:
        f.write(
            json.dumps(
                {
                    "argv": args,
                    "cwd": os.getcwd(),
                    "pid": os.getpid(),
                    "prompt": prompt,
                    "anthropic_key": "ANTHROPIC_API_KEY" in os.environ,
                }
            )
            + "\n"
        )
flag = "--system-prompt" if "--system-prompt" in args else "--append-system-prompt"
system = args[args.index(flag) + 1] if flag in args else ""
if "--restricted" in args:
    for rel, content in json.loads(os.environ.get("FAKE_CLAUDE_EDITS", "{}")).items():
        path = os.path.join(os.getcwd(), rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
sid = "sess-" + str(os.getpid())
emit(
    {
        "type": "system",
        "subtype": "init",
        "session_id": sid,
        "model": "claude-fake",
        "apiKeySource": "ANTHROPIC_API_KEY" if scenario == "api_key" else "none",
    }
)
if scenario == "crash":
    sys.stderr.write("boom\n")
    sys.exit(3)
if scenario == "hang":
    time.sleep(60)
info = {
    "status": "allowed",
    "resetsAt": int(time.time()) + 3600,
    "rateLimitType": "five_hour",
    "overageStatus": "rejected",
    "overageDisabledReason": "out_of_credits",
    "isUsingOverage": False,
    "unifiedWindows": {"five_hour": {"utilization": 0.4, "resetsAt": int(time.time()) + 3600, "status": "allowed"}},
}
if scenario == "overage_on":
    info["overageStatus"] = "allowed"
if scenario == "using_overage":
    info["overageStatus"] = "allowed"
    info["isUsingOverage"] = True
if scenario == "rejected":
    info["status"] = "rejected"
emit({"type": "rate_limit_event", "rate_limit_info": info, "session_id": sid})
text = "PONG" if "connectivity probe" in system else reply_for(purpose_of(system), tag="claude")
half = len(text) // 2
for chunk in (text[:half], text[half:]):
    emit(
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": chunk}},
        }
    )
emit(
    {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": text,
        "session_id": sid,
        "usage": {
            "input_tokens": 10,
            "cache_creation_input_tokens": 5,
            "cache_read_input_tokens": 5,
            "output_tokens": 20,
        },
    }
)
