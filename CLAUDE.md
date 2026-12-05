# CLAUDE.md

This file provides guidance to Claude Code when working in this repository.

Read **AGENTS.md**: it holds the architecture summary, commands, safety rules and style for every
coding agent, and is kept as the single source of truth so the two files cannot drift.

Claude-specific notes:

- ResearchOS itself drives Claude Code: `backend/app/gateway/claude_code.py` runs
  `claude -p --output-format stream-json` under the user's own claude.ai login (ADR 0007,
  `docs/provider-compatibility.md`). Keep it on the unmodified binary, never use `--bare` (it bills
  through `ANTHROPIC_API_KEY`), never read or copy Claude credentials, and keep `--tools ""` and
  `--safe-mode` so ResearchOS's own approval gate stays the only way to write files. The one exception
  is a coding task with a `repo.write` grant (ADR 0008 step 5): `claude_code.coding_args` runs it in the
  task's worktree with `--restricted --tools Read,Edit,Write,Glob,Grep --permission-mode acceptEdits
  --permission-prompts none`, which real tests showed confines it to the worktree. Never add Bash,
  web tools, `--add-dir` or a permission bypass to it.
- The event shapes the adapter relies on (`system/init.apiKeySource`, `rate_limit_event`,
  `stream_event`, `result`) were recorded from Claude Code 2.1.335. If a Claude Code update changes
  them, update `tests/fakes/fake_claude.py` from a real run first, then the adapter.
- Running `scripts/verify_subscription.py` uses the user's plan limits: ask before running it.
- The optional paid Anthropic API adapter (`backend/app/providers/anthropic_provider.py`) uses the
  official `anthropic` SDK. The SDK depends on `httpx2`; tests that mock its transport must use
  `httpx2.MockTransport` (see `tests/test_anthropic_adapter.py`).
