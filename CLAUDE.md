# CLAUDE.md

This file provides guidance to Claude Code when working in this repository.

Read **AGENTS.md**: it holds the architecture summary, commands, safety rules and style for every
coding agent, and is kept as the single source of truth so the two files cannot drift.

Claude-specific notes:

- The Anthropic adapter (`backend/app/providers/anthropic_provider.py`) uses the official `anthropic`
  SDK with streaming. The SDK depends on `httpx2`; tests that mock its transport must use
  `httpx2.MockTransport` (see `tests/test_anthropic_adapter.py`).
- Do not add Claude.ai subscription login, Claude Code or Agent SDK subscription routing as a model
  provider; see ADR 0004 and `docs/providers.md`.
