"""Local Agent Gateway: argv safety, event parsing, billing guard, enablement, sessions, Manual Chat.

No test starts a real vendor CLI. `fakes/fake_claude.py` is a stand-in with the same argv and the
stream-json event shapes recorded from Claude Code 2.1.335, so the real subprocess path is exercised.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
from pathlib import Path

import pytest
from conftest import Harness, decide, pending, start_goal
from fakes.replies import purpose_of, reply_for

from app.gateway.base import RunState
from app.gateway.claude_code import ClaudeCodeAdapter, check_rate_limit
from app.gateway.codex_cli import CodexCLIAdapter, parse_login_status
from app.gateway.gemini_cli import GeminiCLIAdapter, read_selected_auth
from app.gateway.process import clean_env
from app.providers.base import ChatTurn, GatewayBlocked, ModelRequest, ProviderError

FAKES = Path(__file__).parent / "fakes"


def fake_bin(tmp: Path, name: str = "claude", script: str = "fake_claude.py") -> str:
    path = tmp / "bin" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKES / script}" "$@"\n')
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def gateway_env(tmp: Path) -> dict[str, str]:
    return {
        "RESEARCHOS_CLAUDE_BIN": fake_bin(tmp),
        "RESEARCHOS_CODEX_BIN": str(tmp / "missing" / "codex"),
        "RESEARCHOS_GEMINI_BIN": str(tmp / "missing" / "gemini"),
        "RESEARCHOS_PROVIDER_IDLE_TIMEOUT_S": "20",
    }


@pytest.fixture
def scenario(monkeypatch, tmp_path):
    log = tmp_path / "cli-log.jsonl"
    monkeypatch.setenv("FAKE_CLI_LOG", str(log))

    def set_(name: str) -> Path:
        monkeypatch.setenv("FAKE_CLI_SCENARIO", name)
        return log

    set_("ok")
    return set_


@pytest.fixture
async def g(tmp_path, scenario):
    async with Harness(tmp_path / "data", **gateway_env(tmp_path)) as harness:
        yield harness


async def use_cli(h: Harness, pid: str, cli: str, model: str | None = None) -> None:
    for a in await h.get(f"/api/projects/{pid}/agents"):
        r = await h.client.patch(f"/api/projects/{pid}/agents/{a['id']}", json={"cli": cli, "cli_model": model})
        assert r.status_code == 200, r.text


async def set_mode(h: Harness, pid: str, mode: str) -> None:
    r = await h.client.patch(f"/api/projects/{pid}", json={"mode": mode})
    assert r.status_code == 200, r.text


# ---- adapters: argv, environment, parsing ------------------------------------------------------
def test_claude_argv_is_a_list_with_tools_off_and_prompt_on_stdin():
    a = ClaudeCodeAdapter(gateway=None)  # type: ignore[arg-type]
    req = ModelRequest(system='x"; rm -rf / #', messages=[ChatTurn("user", "$(whoami) `id`")], model="sonnet")
    argv, stdin, env = a.build("/bin/claude", req, "/tmp/w")
    assert argv[argv.index("--tools") + 1] == ""
    assert {"--safe-mode", "--strict-mcp-config", "--no-session-persistence"} <= set(argv)
    assert argv[argv.index("--permission-prompts") + 1] == "none"
    assert argv[argv.index("--system-prompt") + 1] == 'x"; rm -rf / #'  # one argv element, no shell
    assert stdin == "$(whoami) `id`" and "$(whoami) `id`" not in argv
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert env == {}


def test_clean_env_removes_every_billing_credential(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.setenv(k, "secret")
    monkeypatch.setenv("HOME_TEST_VAR", "kept")
    env = clean_env()
    assert not any(k in env for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "GEMINI_API_KEY"))
    assert "DEEPSEEK_API_KEY" not in env and env["HOME_TEST_VAR"] == "kept"


def test_claude_events_refuse_api_key_billing():
    a = ClaudeCodeAdapter(gateway=None)  # type: ignore[arg-type]
    with pytest.raises(GatewayBlocked) as e:
        a.handle({"type": "system", "subtype": "init", "apiKeySource": "ANTHROPIC_API_KEY"}, RunState())
    assert e.value.kind == "billing"
    run = RunState()
    assert a.handle({"type": "system", "subtype": "init", "apiKeySource": "none", "session_id": "s1"}, run) == []
    assert run.session_id == "s1"


@pytest.mark.parametrize(
    ("info", "ack", "kind"),
    [
        ({"status": "allowed", "overageStatus": "rejected", "isUsingOverage": False}, False, None),
        ({"status": "allowed", "overageStatus": "allowed", "isUsingOverage": False}, False, "billing"),
        ({"status": "allowed", "overageStatus": "allowed", "isUsingOverage": False}, True, None),
        ({"status": "allowed", "overageStatus": "allowed", "isUsingOverage": True}, True, "billing"),
        ({"status": "allowed"}, False, "billing"),  # overage state unknown -> ask
        ({"status": "rejected", "overageStatus": "rejected", "resetsAt": 99}, False, "quota"),
    ],
)
def test_rate_limit_guard(info, ack, kind):
    if kind is None:
        check_rate_limit(info, acknowledged=ack)
        return
    with pytest.raises(GatewayBlocked) as e:
        check_rate_limit(info, acknowledged=ack)
    assert e.value.kind == kind


def test_claude_error_results_are_classified():
    a = ClaudeCodeAdapter(gateway=None)  # type: ignore[arg-type]
    run = RunState(result={"subtype": "error_during_execution", "is_error": True, "api_error_status": 429})
    with pytest.raises(GatewayBlocked) as e:
        a.finish(run, 1, "")
    assert e.value.kind == "quota"
    run = RunState(result={"subtype": "error_during_execution", "is_error": True, "api_error_status": 500})
    with pytest.raises(ProviderError) as e2:
        a.finish(run, 1, "")
    assert e2.value.retryable and not isinstance(e2.value, GatewayBlocked)
    with pytest.raises(GatewayBlocked) as e3:
        a.finish(RunState(), 1, "Error: Not logged in. Please run /login")
    assert e3.value.kind == "auth"


def test_codex_login_status_and_events():
    assert parse_login_status(0, "Logged in using ChatGPT").billing == "subscription"
    assert parse_login_status(0, "Logged in using an API key - sk-***").billing == "api"
    assert parse_login_status(1, "Not logged in").logged_in is False
    a = CodexCLIAdapter(gateway=None)  # type: ignore[arg-type]
    argv, stdin, _ = a.build(
        "/bin/codex", ModelRequest("SYS", [ChatTurn("user", "hi")], "", reasoning_effort="low"), "/w"
    )
    assert argv[:2] == ["/bin/codex", "exec"] and argv[-1] == "-" and "--json" in argv
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert {"--ephemeral", "--ignore-user-config", "--skip-git-repo-check"} <= set(argv)
    assert stdin.startswith("<instructions>\nSYS") and stdin.endswith("hi")
    run = RunState()
    a.handle({"type": "thread.started", "thread_id": "th1"}, run)
    a.handle({"type": "item.completed", "item": {"type": "agent_message", "text": "answer"}}, run)
    a.handle({"type": "turn.completed", "usage": {"input_tokens": 7, "output_tokens": 3}}, run)
    a.finish(run, 0, "")
    assert (run.session_id, run.final_text, run.usage.input_tokens) == ("th1", "answer", 7)
    bad = RunState()
    a.handle({"type": "turn.failed", "error": {"message": "You've hit your usage limit"}}, bad)
    with pytest.raises(GatewayBlocked) as e:
        a.finish(bad, 1, "")
    assert e.value.kind == "quota"


def test_gemini_events_and_auth_type(tmp_path):
    a = GeminiCLIAdapter(gateway=None, settings_path=tmp_path / "settings.json")  # type: ignore[arg-type]
    argv, stdin, env = a.build("/bin/gemini", ModelRequest("SYS", [ChatTurn("user", "hi")], ""), str(tmp_path))
    assert argv[argv.index("--approval-mode") + 1] == "plan" and stdin == "hi"
    assert Path(env["GEMINI_SYSTEM_MD"]).read_text() == "SYS"
    run = RunState()
    out = a.handle({"type": "message", "role": "assistant", "content": "he", "delta": True}, run)
    assert out[0].text == "he"
    a.handle({"type": "result", "status": "success", "stats": {"input_tokens": 4, "output_tokens": 2}}, run)
    a.finish(run, 0, "")
    assert run.usage.output_tokens == 2
    (tmp_path / "settings.json").write_text(json.dumps({"security": {"auth": {"selectedType": "gemini-api-key"}}}))
    assert read_selected_auth(tmp_path / "settings.json").billing == "api"
    (tmp_path / "settings.json").write_text(json.dumps({"security": {"auth": {"selectedType": "oauth-personal"}}}))
    assert read_selected_auth(tmp_path / "settings.json").billing == "subscription"
    (tmp_path / "settings.json").write_text("{ not json")
    assert read_selected_auth(tmp_path / "settings.json").billing == "unknown"


# ---- gateway enablement -----------------------------------------------------------------------
async def test_status_reports_each_adapter_and_requires_a_probe(g: Harness):
    st = {a["id"]: a for a in (await g.get("/api/gateway?refresh=true"))["adapters"]}
    assert st["claude_code"]["installed"] and st["claude_code"]["auth"]["billing"] == "subscription"
    assert not st["claude_code"]["enabled"] and "verification probe" in st["claude_code"]["reason"]
    assert st["claude_code"]["quota"] is None  # Unknown until the CLI reports it
    assert not st["codex_cli"]["installed"] and not st["codex_cli"]["enabled"]
    assert st["gemini_cli"]["compliance"]["verdict"] == "unconfirmed"
    r = (await g.post("/api/gateway/claude_code/probe")).json()
    assert r["result"]["ok"], r
    st = {a["id"]: a for a in r["adapters"]}
    assert st["claude_code"]["enabled"] and st["claude_code"]["quota"]["overage_status"] == "rejected"
    assert st["claude_code"]["quota"]["windows"]["five_hour"]["utilization"] == 0.4


async def test_probe_records_extra_usage_and_needs_confirmation(g: Harness, scenario):
    scenario("overage_on")
    r = (await g.post("/api/gateway/claude_code/probe")).json()
    claude = next(a for a in r["adapters"] if a["id"] == "claude_code")
    assert r["result"]["ok"] and not claude["enabled"] and "Extra usage" in claude["reason"]
    r = (await g.post("/api/gateway/claude_code/extra-usage", {"acknowledged": True})).json()
    assert next(a for a in r["adapters"] if a["id"] == "claude_code")["enabled"]


async def test_api_key_login_and_shared_deployment_disable_the_adapter(tmp_path, scenario):
    scenario("api_auth")
    async with Harness(tmp_path / "d1", **gateway_env(tmp_path)) as h:
        claude = (await h.get("/api/gateway?refresh=true"))["adapters"][0]
        assert not claude["enabled"] and "billed per token" in claude["reason"]
        assert not (await h.post("/api/gateway/claude_code/probe")).json()["result"]["ok"]
    scenario("ok")
    async with Harness(tmp_path / "d2", RESEARCHOS_DEPLOYMENT="shared", **gateway_env(tmp_path)) as h:
        claude = (await h.get("/api/gateway?refresh=true"))["adapters"][0]
        assert claude["compliance"]["verdict"] == "not_allowed" and not claude["enabled"]


# ---- Subscription Mode end to end (fake CLI) --------------------------------------------------
async def test_subscription_workflow_runs_on_the_cli_with_real_handoffs(g: Harness, scenario, monkeypatch):
    log = scenario("ok")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    pid = await g.project_id()
    await g.post("/api/gateway/claude_code/probe")
    await use_cli(g, pid, "claude_code", "sonnet")
    await set_mode(g, pid, "subscription")
    wid = await start_goal(g, pid)
    wf = await g.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_approval", wf
    [ap] = await pending(g, pid)
    await decide(g, pid, ap["id"], "approve")
    wf = await g.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "completed", wf
    runs = [json.loads(line) for line in log.read_text().splitlines()]
    assert runs and not any(r["anthropic_key"] for r in runs)  # key stripped from the CLI's env
    runs = [r for r in runs if "connectivity probe" not in r["argv"][r["argv"].index("--system-prompt") + 1]]
    assert all(r["argv"][r["argv"].index("--model") + 1] == "sonnet" for r in runs)
    assert all("researchos-claude_code-" in r["cwd"] for r in runs)  # empty temp dir per run
    # T2's prompt carries T1's output: agents pass real information, not the same question twice.
    tasks = await g.get(f"/api/projects/{pid}/tasks")
    assert {t["key"]: t["status"] for t in tasks} == {"T1": "completed", "T2": "completed"}
    ctx = g.ctx
    from sqlalchemy import select

    from app.models import ModelCall

    with ctx.tx() as s:
        calls = list(s.scalars(select(ModelCall)))
    assert calls and all(c.billing == "subscription" and c.cost_usd == 0.0 for c in calls)
    assert all(c.session_id and c.session_id.startswith("sess-") for c in calls)
    assert all(c.tokens_in == 20 and c.tokens_out == 20 for c in calls)
    # Each agent message records what actually answered it, for the vendor badge in the chat.
    msgs = [m for m in await g.get(f"/api/projects/{pid}/messages") if m["author_type"] == "agent"]
    assert msgs and all(
        (m["data"] or {}).get("provider") == "claude_code"
        and m["data"]["model"] == "sonnet"
        and m["data"]["via"] == "subscription"
        for m in msgs
        if m["status"] == "complete"
    )


async def test_plan_limit_pauses_the_workflow_and_resume_continues(g: Harness, scenario):
    scenario("ok")
    pid = await g.project_id()
    await g.post("/api/gateway/claude_code/probe")
    await use_cli(g, pid, "claude_code")
    await set_mode(g, pid, "subscription")
    scenario("rejected")
    wid = await start_goal(g, pid)
    wf = await g.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "paused" and "plan limit" in wf["error"], wf
    # The preflight now refuses without starting a process until the window resets.
    with pytest.raises(GatewayBlocked):
        await g.ctx.gateway.require_usable("claude_code")
    scenario("ok")
    g.ctx.gateway.state["quota"]["claude_code"]["resetsAt"] = 1  # the window has reset
    await g.post(f"/api/projects/{pid}/workflows/{wid}/resume", None, 200)
    await g.idle()
    wf = await g.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_approval", wf


async def test_extra_usage_in_use_stops_immediately(g: Harness, scenario):
    pid = await g.project_id()
    await g.post("/api/gateway/claude_code/probe")
    await use_cli(g, pid, "claude_code")
    await set_mode(g, pid, "subscription")
    scenario("using_overage")
    wid = await start_goal(g, pid)
    wf = await g.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "paused" and "extra (paid) usage" in wf["error"], wf
    assert wf["iterations"] == 1  # never retried


async def test_pause_kills_a_running_cli_process(g: Harness, scenario):
    pid = await g.project_id()
    await g.post("/api/gateway/claude_code/probe")
    await use_cli(g, pid, "claude_code")
    await set_mode(g, pid, "subscription")
    log = scenario("hang")
    r = await g.post(f"/api/projects/{pid}/messages", {"content": "goal", "mode": "goal"}, 201)
    wid = r.json()["workflow"]["id"]
    for _ in range(100):
        if g.ctx.gateway.sessions.active:
            break
        await asyncio.sleep(0.05)
    [active] = g.ctx.gateway.session_view()["active"]
    await g.post(f"/api/projects/{pid}/workflows/{wid}/pause", None, 200)
    await g.idle()
    assert not g.ctx.gateway.sessions.active
    hung_pid = json.loads(log.read_text().splitlines()[-1])["pid"]
    with pytest.raises(ProcessLookupError):
        os.kill(hung_pid, 0)
    assert active["adapter"] == "claude_code"


async def test_disabled_cli_falls_back_to_manual_chat_and_import_resumes(g: Harness):
    """Default team: the engineer is on Codex (not installed here) -> its task becomes a manual prompt."""
    pid = await g.project_id()
    await g.post("/api/gateway/claude_code/probe")
    agents = await g.get(f"/api/projects/{pid}/agents")
    for a in agents:
        cli = "codex_cli" if a["handle"] == "engineer" else "claude_code"
        await g.client.patch(f"/api/projects/{pid}/agents/{a['id']}", json={"cli": cli})
    await set_mode(g, pid, "subscription")
    wid = await start_goal(g, pid)
    wf = await g.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_input", wf
    [req] = await g.get(f"/api/projects/{pid}/manual?status=pending")
    assert req["target"].startswith("ChatGPT") and "not found" in req["reason"]
    assert "T1" in req["prompt"] or "Survey" in req["prompt"]  # T2's prompt includes T1's result
    assert "Task result from claude" in req["prompt"]
    await g.post(f"/api/projects/{pid}/manual/{req['id']}/reply", {"reply": reply_for("execute_task", "chatgpt")}, 200)
    await g.idle()
    relayed = [m for m in await g.get(f"/api/projects/{pid}/messages") if (m["data"] or {}).get("via") == "manual"]
    assert relayed and relayed[0]["data"]["provider"] == "manual"  # not the agent's configured Codex
    await g.idle()
    # The engineer reviews its teammates' work (T1, from Claude) as another manual prompt, but not its own.
    [review] = await g.get(f"/api/projects/{pid}/manual?status=pending")
    assert review["purpose"] == "review" and "Task result from claude" in review["prompt"]
    assert "Task result from chatgpt" not in review["prompt"]
    await answer_all(g, pid, "chatgpt")
    wf = await g.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_approval", wf
    msgs = await g.get(f"/api/projects/{pid}/messages")
    assert any("Task result from chatgpt" in m["content"] for m in msgs)
    # The engineer's own task (T2, from Codex/ChatGPT) was reviewed by a teammate on Claude Code.
    reviews = [m for m in msgs if m["kind"] == "review"]
    assert len(reviews) == 2 and {m["agent_id"] for m in reviews} != {review["agent_id"]}


# ---- Manual Chat Mode --------------------------------------------------------------------------
async def answer_all(h: Harness, pid: str, tag: str = "web") -> int:
    n = 0
    while True:
        reqs = await h.get(f"/api/projects/{pid}/manual?status=pending")
        if not reqs:
            return n
        req = reqs[0]
        await h.post(
            f"/api/projects/{pid}/manual/{req['id']}/reply",
            {"reply": reply_for(purpose_of(req["prompt"]), tag)},
            200,
        )
        await h.idle()
        n += 1


async def test_manual_mode_runs_the_whole_workflow_without_any_model_access(h: Harness):
    pid = await h.project_id()
    await set_mode(h, pid, "manual")
    wid = await start_goal(h, pid)
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_input"
    [req] = await h.get(f"/api/projects/{pid}/manual?status=pending")
    assert req["purpose"] == "plan" and "JSON schema for this reply (plan)" in req["prompt"]
    # A reply without the JSON block is rejected and the prompt goes back to the inbox.
    await h.post(f"/api/projects/{pid}/manual/{req['id']}/reply", {"reply": "just prose"}, 200)
    await h.idle()
    invalid = await h.get(f"/api/projects/{pid}/manual?status=invalid")
    assert invalid and invalid[0]["error"]
    assert len(await h.get(f"/api/projects/{pid}/manual?status=pending")) == 1
    answered = await answer_all(h, pid)
    assert answered >= 6  # plan, two tasks, two reviews (nobody reviews their own task), proposal
    # Re-running the review phase after each import does not repeat a finished review.
    reviews = [m for m in await h.get(f"/api/projects/{pid}/messages") if m["kind"] == "review"]
    review_reqs = [q for q in await h.get(f"/api/projects/{pid}/manual") if q["purpose"] == "review"]
    assert len(reviews) == 2 and len(review_reqs) == 2
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "waiting_approval"
    [ap] = await pending(h, pid)
    await decide(h, pid, ap["id"], "approve")
    await answer_all(h, pid)  # the report
    wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
    assert wf["status"] == "completed" and wf["cost_usd"] == 0.0, wf


async def test_manual_reply_rules(h: Harness):
    pid = await h.project_id()
    await set_mode(h, pid, "manual")
    wid = await start_goal(h, pid)
    [req] = await h.get(f"/api/projects/{pid}/manual?status=pending")
    r = await h.post(f"/api/projects/{pid}/manual/{req['id']}/reply", {"reply": "   "})
    assert r.status_code == 400
    other = (await h.post("/api/projects", {"name": "Other"}, 201)).json()["id"]
    r = await h.post(f"/api/projects/{other}/manual/{req['id']}/reply", {"reply": "x"})
    assert r.status_code == 404
    await h.post(f"/api/projects/{pid}/workflows/{wid}/cancel", None, 200)
    assert (await h.get(f"/api/projects/{pid}/manual?status=cancelled"))[0]["id"] == req["id"]
    r = await h.post(f"/api/projects/{pid}/manual/{req['id']}/reply", {"reply": reply_for("plan")})
    assert r.status_code == 409


async def test_manual_chat_reply_and_handoff(h: Harness):
    pid = await h.project_id()
    await set_mode(h, pid, "manual")
    await h.post(f"/api/projects/{pid}/messages", {"content": "What should we read first?"}, 201)
    await h.idle()
    [req] = await h.get(f"/api/projects/{pid}/manual?status=pending")
    handoff = (
        "Asking the researcher.\n\n```json\n"
        + json.dumps({"handoff": "researcher", "handoff_message": "Suggest a first paper to read."})
        + "\n```"
    )
    await h.post(f"/api/projects/{pid}/manual/{req['id']}/reply", {"reply": handoff}, 200)
    await h.idle()
    [nxt] = await h.get(f"/api/projects/{pid}/manual?status=pending")
    assert "Suggest a first paper" in nxt["prompt"]
    await h.post(f"/api/projects/{pid}/manual/{nxt['id']}/reply", {"reply": reply_for("chat", "gemini-web")}, 200)
    await h.idle()
    msgs = [m for m in await h.get(f"/api/projects/{pid}/messages") if m["author_type"] == "agent"]
    assert [m["content"] for m in msgs][-2:] == ["Asking the researcher.", "Hello from gemini-web."]


async def test_subscription_mode_without_any_enabled_cli_never_touches_a_paid_api(tmp_path, scenario):
    env = gateway_env(tmp_path)
    env["RESEARCHOS_CLAUDE_BIN"] = str(tmp_path / "missing" / "claude")
    async with Harness(tmp_path / "data", DEEPSEEK_API_KEY="sk-test", **env) as h:
        pid = await h.project_id()
        await set_mode(h, pid, "subscription")
        wid = await start_goal(h, pid)
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_input"  # Manual Chat fallback, not DeepSeek
        dash = await h.get(f"/api/projects/{pid}/dashboard")
        assert dash["usage"]["calls"] == 0


async def test_default_mode_applies_to_new_projects_but_never_a_disabled_paid_mode(tmp_path):
    async with Harness(tmp_path / "a", RESEARCHOS_DEFAULT_MODE="subscription") as h:
        assert (await h.get("/api/projects"))[0]["mode"] == "subscription"
    async with Harness(tmp_path / "b", RESEARCHOS_DEFAULT_MODE="live") as h:
        assert (await h.get("/api/projects"))[0]["mode"] == "mock"


@pytest.mark.parametrize(
    "reply",
    [
        # copied from a web app: rendered code block, fences lost
        'Survey text.\n  - a query\n\n{\n  "summary": "s", "findings": [], "open_questions": [], "tool_calls": []\n}\n',
        # only the JSON
        '{\n  "summary": "s", "findings": [], "open_questions": [], "tool_calls": []\n}',
        # the web app's code-block label was copied too
        'Survey text.\n\nJSON\n{"summary": "s", "findings": [], "open_questions": [], "tool_calls": []}',
    ],
)
def test_reply_with_a_bare_trailing_json_object_is_accepted(reply):
    from app.orchestration import prompts

    visible, data, reason = prompts.split_reply_detailed(reply)
    assert reason == "" and data["summary"] == "s"
    assert "JSON" not in visible and "{" not in visible
    prompts.parse_output("execute_task", data, reason)


def test_json_in_the_middle_of_prose_is_still_rejected():
    from app.orchestration import prompts

    _, data, reason = prompts.split_reply_detailed('Text {"summary": "s"} and more text afterwards.')
    assert data is None and reason


# ---- passing work between agents: context budgets --------------------------------------------
def test_fit_sections_keeps_short_outputs_whole_and_marks_cuts():
    from app.orchestration.text import fit_sections

    out = fit_sections([("### T1", "α" * 5000), ("### T2", "β" * 300)], 60_000)
    assert out.count("α") == 5000 and "truncated" not in out
    out = fit_sections([("### T1", "α" * 50_000), ("### T2", "β" * 300), ("### T3", "γ" * 50_000)], 20_000)
    assert out.count("β") == 300  # the short one is untouched
    assert out.count("α") == out.count("γ") == (20_000 - 300) // 2
    assert out.count("[truncated by ResearchOS: showing 9,850 of 50,000 characters]") == 2


async def test_plan_leaves_review_proposal_and_report_to_the_platform(h: Harness, monkeypatch):
    """The manager once planned a "decision brief" task, which duplicated the proposal step."""
    from app.orchestration import prompts

    system = prompts.system_prompt("x", "plan", "")
    assert "never plan a task that reviews or checks a teammate's" in system
    assert "summary," in system and "decision brief" in system
    pid = await h.project_id()
    wid = await start_goal(h, pid)
    with h.ctx.tx() as s:
        from app.models import Workflow

        wf = s.get(Workflow, wid)
        wf.phase, wf.revision = "planning", 1  # re-plan, so a fresh plan call is made
    seen = {}

    async def fake_call(**kw):
        seen.update(kw)
        raise RuntimeError("stop after capturing the prompt")

    monkeypatch.setattr(h.ctx.engine, "_call", fake_call)
    with pytest.raises(RuntimeError):
        await h.ctx.engine._plan(wid)
    assert seen["purpose"] == "plan" and "Do not plan tasks for those steps" in seen["prompt"]
    assert "review or check another task's output" in seen["prompt"]


async def test_review_gets_full_outputs_and_acceptance_criteria(h: Harness, monkeypatch):
    from app.models import Task, Workflow

    pid = await h.project_id()
    wid = await start_goal(h, pid)
    long_output = "Finding. " * 700  # ~6,300 characters, more than the old 3,000-character cut
    with h.ctx.tx() as s:
        wf = s.get(Workflow, wid)
        from sqlalchemy import select

        tasks = list(s.scalars(select(Task).where(Task.workflow_id == wid)))
        for t in tasks:
            t.output = long_output
            t.status = "completed"
        criteria = tasks[0].acceptance_criteria
        wf.phase = "reviewing"
    seen: list[dict] = []

    async def fake_call(**kw):
        from app.models import Message

        seen.append(kw)
        with h.ctx.tx() as s:
            m = Message(project_id=pid, workflow_id=wid, author_type="agent", agent_id=kw["agent_id"], kind="review")
            s.add(m)
            s.flush()
            return "", None, m.id

    monkeypatch.setattr(h.ctx.engine, "_call", fake_call)
    await h.ctx.engine._review(wid)
    prompts_text = "\n".join(c["prompt"] for c in seen)
    assert prompts_text.count(long_output.strip()) == len(tasks)  # every task reviewed exactly once
    for c in seen:
        assert "truncated by ResearchOS" not in c["prompt"].split("Acceptance criteria", 1)[1]
    assert criteria and all(c in prompts_text for c in criteria)
    # Nobody reviews their own task.
    with h.ctx.tx() as s:
        authors = {t.title: t.assignee_id for t in s.scalars(select(Task).where(Task.workflow_id == wid))}
    for c in seen:
        assert all(authors[title] != c["agent_id"] for title in c["meta"]["task_titles"])


# ---- Antigravity CLI ---------------------------------------------------------------------------
def test_antigravity_argv_keeps_the_harness_and_denies_tools_and_credits():
    from app.gateway.antigravity_cli import AntigravityCLIAdapter

    a = AntigravityCLIAdapter(gateway=None)  # type: ignore[arg-type]
    req = ModelRequest(
        "SYS RULES", [ChatTurn("user", "the task $(id)")], "gemini-4-carbon-medium", reasoning_effort="low"
    )
    argv, stdin, env = a.build("/bin/agy", req, "/w")
    assert "-p" not in argv and "--print" not in argv  # -p would put the prompt on argv
    assert argv[argv.index("--input-format") + 1] == argv[argv.index("--output-format") + 1] == "stream-json"
    assert json.loads(argv[argv.index("--settings") + 1]) == {"useG1Credits": False, "toolPermission": "strict"}
    assert "--dangerously-skip-permissions" not in argv and "--system-prompt" not in " ".join(argv)
    assert argv[argv.index("--model") + 1] == "gemini-4-carbon-medium" and "--sandbox" in argv
    msg = json.loads(stdin)
    assert msg["event"] == "user" and "SYS RULES" in msg["message"]["content"]
    assert msg["message"]["content"].endswith("the task $(id)") and all("$(id)" not in x for x in argv)


def test_antigravity_usage_parsing():
    from app.gateway.antigravity_cli import parse_usage

    out = (
        "Gemini Models\tWeekly Limit Remaining\t99%\t2026-12-10T06:57:24Z\n"
        "Gemini Models\tFive Hour Limit Remaining\t0%\t2026-12-04T09:06:09Z\n"
        "Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z\n"
    )
    info = parse_usage(out)
    assert info["status"] == "rejected" and info["rateLimitType"] == "five_hour" and info["resetsAt"]
    assert info["unifiedWindows"]["weekly"]["utilization"] == 0.01
    assert info["overageStatus"] == "disabled" and not info["isUsingOverage"]
    assert parse_usage("garbage") is None


def test_antigravity_empty_answer_after_a_denied_tool_is_a_failed_call():
    from app.gateway.antigravity_cli import AntigravityCLIAdapter

    a = AntigravityCLIAdapter(gateway=None)  # type: ignore[arg-type]
    run = RunState()
    a.handle(
        {
            "event": "step_update",
            "step_update": {"step_type": "tool", "state": "DONE", "tool_info": {"name": "search_web"}},
        },
        run,
    )
    a.handle({"event": "result", "result": {"status": "SUCCESS", "response": "", "usage": {}}}, run)
    with pytest.raises(ProviderError) as e:
        a.finish(run, 0, "")
    assert "search_web" in str(e.value) and e.value.retryable
    bad = RunState()
    a.handle({"event": "result", "result": {"status": "ERROR", "error": "Quota exceeded for model"}}, bad)
    with pytest.raises(GatewayBlocked) as q:
        a.finish(bad, 1, "")
    assert q.value.kind == "quota"


def agy_env(tmp: Path) -> dict[str, str]:
    return {**gateway_env(tmp), "RESEARCHOS_ANTIGRAVITY_BIN": fake_bin(tmp, "agy", "fake_agy.py")}


async def test_cross_vendor_workflow_with_antigravity_researcher(tmp_path, scenario, monkeypatch):
    log = scenario("ok")
    monkeypatch.setenv("FAKE_AGY_SCENARIO", "ok")
    async with Harness(tmp_path / "data", **agy_env(tmp_path)) as h:
        st = {a["id"]: a for a in (await h.get("/api/gateway?refresh=true"))["adapters"]}
        ag = st["antigravity_cli"]
        assert ag["compliance"]["verdict"] == "allowed" and ag["auth"]["billing"] == "subscription"
        assert ag["quota"]["windows"]["five_hour"]["utilization"] == 0.05 and ag["billing_confirmed"]
        assert (await h.post("/api/gateway/antigravity_cli/probe")).json()["result"]["ok"]
        assert (await h.post("/api/gateway/claude_code/probe")).json()["result"]["ok"]
        pid = await h.project_id()
        agents = {a["handle"]: a for a in await h.get(f"/api/projects/{pid}/agents")}
        assert agents["researcher"]["cli"] == "antigravity_cli"  # the new default
        await h.client.patch(f"/api/projects/{pid}/agents/{agents['engineer']['id']}", json={"cli": "claude_code"})
        await set_mode(h, pid, "subscription")
        wid = await start_goal(h, pid)
        wf = await h.get(f"/api/projects/{pid}/workflows/{wid}")
        assert wf["status"] == "waiting_approval", wf
        runs = [json.loads(x) for x in log.read_text().splitlines()]
        agy_runs = [r for r in runs if r.get("cli") == "agy" and "connectivity probe" not in r["content"]]
        # Antigravity ran the researcher's task, then reviewed the engineer's task: the engineer is the
        # reviewer and on Claude Code, so its own work goes to a teammate on another vendor's CLI.
        assert len(agy_runs) == 2 and "Survey approaches" in agy_runs[0]["content"]
        assert "Review your teammates" in agy_runs[1]["content"] and "Design the framework" in agy_runs[1]["content"]
        assert "Survey approaches" not in agy_runs[1]["content"].split("Review your teammates", 1)[1]
        # The engineer's task (T2, on Claude) received the Antigravity researcher's output.
        claude_t2 = [r for r in runs if r.get("cli") != "agy" and "Design the framework" in json.dumps(r)]
        assert claude_t2
        msgs = await h.get(f"/api/projects/{pid}/messages")
        assert any("Task result from antigravity" in m["content"] for m in msgs)


async def test_antigravity_exhausted_plan_pauses_before_starting(tmp_path, scenario, monkeypatch):
    monkeypatch.setenv("FAKE_AGY_SCENARIO", "exhausted")
    async with Harness(tmp_path / "data", **agy_env(tmp_path)) as h:
        await h.get("/api/gateway?refresh=true")
        with pytest.raises(GatewayBlocked) as e:
            await h.ctx.gateway.require_usable("antigravity_cli")
        assert e.value.kind in ("quota", "disabled")


async def test_antigravity_logged_out_is_not_enabled(tmp_path, monkeypatch, scenario):
    monkeypatch.setenv("FAKE_AGY_SCENARIO", "logged_out")
    async with Harness(tmp_path / "data", **agy_env(tmp_path)) as h:
        ag = {a["id"]: a for a in (await h.get("/api/gateway?refresh=true"))["adapters"]}["antigravity_cli"]
        assert ag["auth"]["logged_in"] is False and not ag["enabled"] and "sign in" in ag["reason"]


# ---- Peer review assignment ---------------------------------------------------------------------
def _agent(aid: str, role: str, cli: str, position: int):
    from app.models import Agent

    return Agent(id=aid, project_id="p", handle=aid, name=aid, role=role, cli=cli, position=position)


def _task(key: str, assignee: str):
    from app.models import Task

    return Task(id=key, key=key, title=key, assignee_id=assignee)


def test_review_assignment_sends_the_reviewers_own_tasks_to_another_vendor():
    from app.orchestration.phases import review_assignments

    manager = _agent("manager", "manager", "claude_code", 0)
    researcher = _agent("researcher", "researcher", "antigravity_cli", 1)
    engineer = _agent("engineer", "reviewer", "codex_cli", 2)
    team = [manager, researcher, engineer]
    tasks = [_task("T1", "researcher"), _task("T2", "engineer"), _task("T3", "engineer"), _task("T4", "manager")]
    got = {a.id: [t.key for t in ts] for a, ts in review_assignments(tasks, team, engineer)}
    # Default team: all three CLIs differ, so the manager breaks the tie.
    assert got == {"engineer": ["T1", "T4"], "manager": ["T2", "T3"]}

    # Same vendor as the author is the last resort: the researcher on another CLI wins over the manager.
    manager.cli = "codex_cli"
    got = {a.id: [t.key for t in ts] for a, ts in review_assignments(tasks, team, engineer)}
    assert got == {"engineer": ["T1", "T4"], "researcher": ["T2", "T3"]}

    # Everyone on one CLI: the manager, then team order.
    for a in team:
        a.cli = "claude_code"
    got = {a.id: [t.key for t in ts] for a, ts in review_assignments(tasks, team, engineer)}
    assert got["manager"] == ["T2", "T3"]


def test_review_assignment_alone_reviews_own_work():
    from app.orchestration.phases import review_assignments

    solo = _agent("solo", "manager", "claude_code", 0)
    [(reviewer, tasks)] = review_assignments([_task("T1", "solo")], [solo], solo)
    assert reviewer is solo and [t.key for t in tasks] == ["T1"]
