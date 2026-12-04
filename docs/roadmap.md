# Roadmap

Status as of v0.1.0. "Planned" means not implemented.

## Done in v0.1

- Three default agents with editable name, handle, role, system prompt, provider, model, tools and
  output budget; custom agents.
- Group chat with @mentions, manager hand-off, streaming, Markdown, code and LaTeX.
- Goal workflows: plan → persisted tasks with dependencies → execution → peer review → proposal →
  human decision → report.
- Backend-enforced approval gates for gated tool calls and research decisions; approve, reject and
  request changes; resume after restart.
- Execution limits (model calls, tokens, estimated cost, active time, retries, re-plans); pause,
  resume, stop and retry.
- Per-project workspace with upload, browse, preview, download and delete; decision records.
- Shared memory with verification status and keyword retrieval.
- Dashboard with honest usage reporting; activity log; light/dark mode; mobile layout.
- Provider adapters for DeepSeek (default team), OpenAI, Anthropic, Gemini and OpenAI-compatible
  APIs, Mock provider; `scripts/verify_live.py` for real-call verification (DeepSeek verified live).
- Per-agent reasoning effort; idle and total timeouts for streaming calls.
- Docker image and Compose file; CI for lint, tests, E2E and Docker build.

## Planned

- **Verify OpenAI, Anthropic and Gemini live** (DeepSeek done 2026-12-04) and record the results in
  `docs/providers.md`.
- Parallel execution of independent tasks.
- Multi-turn native tool calling (read a file, then act on it) behind the same policy gate.
- Per-agent spending caps and per-provider rate limiting.
- Semantic memory search (embeddings, `sqlite-vec`), memory summarisation.
- Text extraction from PDF uploads for agent context.
- Authentication and multi-user access control before any non-local deployment.
- Alembic migrations.
- Ollama preset and a local-model setup guide.
- Sandboxed code execution (container, no network, CPU/memory/time limits) behind approval.
- User-defined workflow templates (possibly on LangGraph, see ADR 0001).
- Export a workflow as a single Markdown/PDF bundle.

## Candidates under policy review

- Official CLI adapters (Codex CLI, Gemini CLI) under the user's own account, only if the vendor
  documents that use as supported. See `docs/providers.md`.
