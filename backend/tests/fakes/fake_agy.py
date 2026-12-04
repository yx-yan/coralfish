"""Stand-in for the Antigravity CLI (`agy`) with the event shapes recorded from agy 1.5.24.

FAKE_AGY_SCENARIO: ok | exhausted (Gemini 5h window at 0%) | tool_denied (empty answer) | logged_out.
Each run appends its argv and settings to FAKE_CLI_LOG (if set).
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from replies import purpose_of, reply_for  # noqa: E402

scenario = os.environ.get("FAKE_AGY_SCENARIO", "ok")
args = sys.argv[1:]


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


if args == ["--version"]:
    print("1.5.24")
    sys.exit(0)
if args == ["usage"]:
    if scenario == "logged_out":
        print("Error: authentication required. Run agy to sign in.")
        sys.exit(1)
    five = "0%" if scenario == "exhausted" else "95%"
    print("Gemini Models\tWeekly Limit Remaining\t99%\t2026-12-10T06:57:24Z")
    print(f"Gemini Models\tFive Hour Limit Remaining\t{five}\t2099-12-04T09:06:09Z")
    print("Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z")
    sys.exit(0)

line = sys.stdin.readline()
content = json.loads(line)["message"]["content"]
log = os.environ.get("FAKE_CLI_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps({"cli": "agy", "argv": args, "cwd": os.getcwd(), "content": content}) + "\n")
cid = "conv-" + str(os.getpid())
emit({"event": "init", "conversation_id": cid, "init": {"cwd": os.getcwd(), "permission_mode": "strict"}})
emit(
    {
        "event": "step_update",
        "step_update": {"conversation_id": cid, "step_index": 0, "state": "DONE", "step_type": "user_input"},
    }
)
usage = {"input_tokens": 100, "output_tokens": 30, "thinking_tokens": 10, "cache_read_tokens": 0, "total_tokens": 140}
if scenario == "tool_denied":
    emit(
        {
            "event": "step_update",
            "step_update": {
                "conversation_id": cid,
                "step_index": 1,
                "state": "DONE",
                "step_type": "tool",
                "tool_info": {"name": "search_web"},
            },
        }
    )
    emit(
        {
            "event": "result",
            "result": {"conversation_id": cid, "status": "SUCCESS", "response": "", "num_turns": 1, "usage": usage},
        }
    )
    sys.stderr.write("jetski: no output produced - a tool required a permission headless mode cannot prompt for\n")
    sys.exit(0)
text = "PONG" if "connectivity probe" in content else reply_for(purpose_of(content), tag="antigravity")
for i, chunk in enumerate((text[: len(text) // 2], text[len(text) // 2 :])):
    emit(
        {
            "event": "step_update",
            "step_update": {
                "conversation_id": cid,
                "step_index": 1,
                "state": "ACTIVE" if i == 0 else "DONE",
                "step_type": "agent_response",
                "text_delta": chunk,
            },
        }
    )
emit(
    {
        "event": "result",
        "result": {"conversation_id": cid, "status": "SUCCESS", "response": text, "num_turns": 1, "usage": usage},
    }
)
