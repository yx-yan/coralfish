# AGENTS.md

Guidance for coding agents (Codex, Claude Code and others) working on this repository.

## What this is

YanX ResearchOS: a local-first multi-agent workspace. A FastAPI backend runs a persisted workflow
state machine (plan → tasks → review → proposal → human decision → report); a React app shows chat,
a task board, approvals, files and memory. Read `docs/architecture.md` first, then the ADRs in
`docs/decisions/`.

## Layout

```
backend/app/
  orchestration/engine.py   state machine, model calls, retries, budgets, approvals, chat routing
  orchestration/prompts.py  per-purpose instructions, JSON schemas, reply parsing
  providers/                mock, openai (+deepseek, +compatible), anthropic, gemini adapters; registry; prices
  tools/__init__.py         tool catalogue, ToolPolicy, ToolExecutor (the approval gate)
  services/workspace.py     confined per-project file access
  services/context.py       AppContext: settings, db, event bus, engine; default limits; seeding
  memory/__init__.py        memory store and retrieval
  api/routes.py             REST + SSE
  models/__init__.py        SQLAlchemy models
backend/tests/              Pytest (in-process app via httpx ASGITransport; Mock provider, no network)
frontend/src/               React app (pages/, components/, lib/)
frontend/e2e/               Playwright tests (start the backend serving frontend/dist)
config/pricing.json         USD per million tokens, for cost estimates only
docs/                       architecture, security, providers, roadmap, ADRs, screenshots
```

## Commands

```bash
scripts/setup.sh                  # first time
scripts/dev.sh                    # run locally
scripts/check.sh [--e2e]          # everything CI runs

cd backend && .venv/bin/python -m pytest -q          # backend tests
cd backend && .venv/bin/ruff check . && .venv/bin/ruff format .
cd frontend && npm run lint && npm run typecheck && npm test
cd frontend && npm run build && npm run test:e2e     # E2E uses the built app
SCREENSHOTS=1 npm run test:e2e                        # refresh docs/screenshots from a real run
```

## Rules

- **Approvals are enforced in code.** Never move a permission decision into a prompt. New tools go
  into `TOOLS` with a risk level, are evaluated by `ToolPolicy`, and gated calls must raise
  `ApprovalRequired` without `approved=True`. Add tests in `test_security.py`.
- **All file access goes through `Workspace.resolve`.** No `open()` on user-supplied paths.
- **Every query is scoped by project id.** Use `_owned()` in routes.
- **The database is the source of truth.** Events are notifications; the UI refetches.
- **Each engine step commits before the next starts**, so restarts resume cleanly. Do not hold
  workflow state only in memory.
- **Never fabricate data.** Mock output is labelled simulated and contains no invented citations.
  Unknown tokens or cost stay `None` and render as "unavailable".
- **Secrets** come from `Settings` (`SecretStr`), never reach the API or logs, and are listed in
  `Settings.secret_values()` for redaction. Never commit `.env` or `data/`.
- **No real API calls in tests.** Use the Mock provider or mocked transports. Real-call checks live in
  `scripts/verify_live.py` and are run by a human, never in CI.
- Keep the server bound to loopback; there is no authentication.
- Do not mark Planned features as done in docs. Screenshots must come from real runs.

## Style

Python 3.12, Ruff (line length 120), type hints. TypeScript strict, ESLint, Prettier (width 110),
Tailwind utility classes, `@/` imports. UI text in English.
