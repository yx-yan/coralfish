# AGENTS.md

Guidance for coding agents (Codex, Claude Code and others) working on this repository.

## What this is

Coralfish: a local-first multi-agent workspace. A FastAPI backend runs a persisted workflow
state machine (plan → tasks → review, with automatic rework rounds → optional autopilot completion check that re-plans → proposal → human decision → report); a React app shows a
studio per project (agent sidebar, a canvas of cards, a conversation drawer) with approvals, Manual
Chat, files and memory. **Subscription-first**: agents run on the
vendors' official CLIs under the user's own login through the Local Agent Gateway, with Manual Chat
as the fallback; paid APIs are an optional extension that is off by default. Read
`docs/architecture.md` first, then `docs/provider-compatibility.md` and the ADRs in
`docs/decisions/` (ADR 0007 supersedes 0004; ADR 0008, repository access, coding and experiments, is accepted; ADR 0009, local project folders and the canvas file, ADR 0010, Manager self-staffing, ADR 0011, opening an existing folder in place, and ADR 0012, autopilot, are accepted and implemented).

**The v2 redesign is complete** (all steps of [`docs/redesign-v2.md`](docs/redesign-v2.md) are done).
Read that file before changing the frontend, the project model or agent management: it records the
owner's decisions and the design the UI follows.

## Layout

```
backend/app/
  orchestration/engine.py   Engine: runner, public operations (pause, resume, retry...), shared helpers
  orchestration/phases.py   phase handlers: synthesize, report; combines the four phase mixins below
  orchestration/planning.py, execution.py, coding.py, review.py   plan and grants; tasks in parallel, read
                            rounds, tool calls; worktrees, code check, tests; peer review and rework
  orchestration/judge.py    autopilot (ADR 0012): completion check after review, automatic re-plan, stop rules
  orchestration/calls.py    the single place where models are called; usage records, budgets, stream timeouts
  orchestration/approvals.py, chat.py, manual.py   human decisions, chat routing, Manual Chat
  orchestration/experiments.py  experiment runs: Job rows, approval per run, worker, waiting_job, restart
  orchestration/common.py, text.py                 exceptions and constants; context budgets
  orchestration/prompts.py  per-purpose instructions, JSON schemas, reply parsing
  gateway/                  Local Agent Gateway: process.py, claude_code.py, codex_cli.py, antigravity_cli.py, gemini_cli.py,
                            compliance.py (vendor verdicts + sources), gateway.py (detect, enable, billing, probes)
  providers/                ModelProvider interface, router (registry.py: mode -> backend), mock, optional
                            paid API adapters (openai/+deepseek/+compatible, anthropic, gemini), prices
  tools/__init__.py         tool catalogue, ToolPolicy, ToolExecutor (the approval gate)
  services/workspace.py     confined per-project file access; PDFs read as text via services/pdftext.py
  services/repo.py          RepoView: read-only, confined view of an attached git repository (ADR 0008)
  services/worktree.py      coding-task worktrees: create, check and commit outside the sandbox
  services/stage.py         in-place projects (ADR 0011): copy the folder for a coding run, write checked changes back
  services/jobs.py          commands under sandbox-exec: profile, limits, process watchdog (ADR 0008 step 4)
  services/commands.py      experiment command templates: typed placeholders, checked values, argv
  services/context.py       AppContext: settings, db, event bus, engine; default limits; seeding
  memory/__init__.py        memory store and retrieval
  api/routes.py             mounts one router per area under /api, in declaration order; error handlers
  api/deps.py               Ctx dependency, project lookups, shared constants
  api/projects.py, agents.py, canvas.py, workflows.py, code_runs.py, files.py, memory.py (+ SSE), gateway.py
  models/__init__.py        SQLAlchemy models
  migrate.py, migrations/   Alembic migrations, run at startup (backup first; foreign keys off while migrating)
backend/tests/              Pytest (in-process app via httpx ASGITransport; Mock provider, no network)
backend/tests/fakes/        fake_claude.py (stand-in CLI with recorded event shapes), canned replies
frontend/src/               React app: screens and sheets in app/ (their bodies in app/panels/), primitives in
                            ui/, design tokens in theme/, shared lib/; components/ holds shared pieces
                            (ApprovalCard, Markdown, Gateway and permissions panels) in the first UI's style
frontend/e2e/               Playwright tests (start the backend serving frontend/dist)
desktop/macos/              Coralfish.app: Swift window (WKWebView) that starts or reuses the local server
config/pricing.json         USD per million tokens, for cost estimates only
config/cli_models.json      models offered per CLI (Agent sheet); the only models Manager proposals may use
docs/                       architecture, security, providers, roadmap, ADRs, screenshots
```

## Commands

```bash
scripts/setup.sh                  # first time
scripts/dev.sh                    # run locally
scripts/check.sh [--e2e]          # everything CI runs
backend/.venv/bin/python scripts/verify_subscription.py [--workflow]   # REAL CLI calls; a human runs it

cd backend && .venv/bin/python -m pytest -q          # backend tests
cd backend && .venv/bin/ruff check . && .venv/bin/ruff format .
cd frontend && npm run lint && npm run typecheck && npm test
cd frontend && npm run build && npm run test:e2e     # E2E uses the built app
SCREENSHOTS=1 npm run test:e2e                        # refresh docs/screenshots from a real run
```

## Rules

- **Approvals are enforced in code.** Never move a permission decision into a prompt. Task permissions
  (ADR 0008) are decided by `app/permissions.py` against the human's ceiling; the manager only requests. New tools go
  into `TOOLS` with a risk level, are evaluated by `ToolPolicy`, and gated calls must raise
  `ApprovalRequired` without `approved=True`. Add tests in `test_security.py`.
- **All file access goes through `Workspace.resolve`** (or `RepoView.resolve` for an attached
  repository, which is read-only and never written). No `open()` on user-supplied paths.
- **In-place projects (ADR 0011)** write into the owner's own folder: agent writes are decided by the
  `repo.write` ceiling in `ToolPolicy`, coding CLIs run on a copy (`services/stage.py`), and checked
  changes are written back through `Workspace`, skipping files the owner changed. Never run git in the
  owner's folder and never let a CLI run in it directly.
- **Every query is scoped by project id.** Use `_owned()` in routes.
- **Every model change needs a migration.** Run `scripts/new_migration.sh "what changes"`, review the
  file, and keep `test_migration.py` green (it fails when models and migrations differ). Never edit a
  released migration; add a new one.
- **The database is the source of truth.** Events are notifications; the UI refetches.
- **Each engine step commits before the next starts**, so restarts resume cleanly. Do not hold
  workflow state only in memory.
- **Never fabricate data.** Mock output is labelled simulated and contains no invented citations.
  Unknown tokens or cost stay `None` and render as "unavailable".
- **Secrets** come from `Settings` (`SecretStr`), never reach the API or logs, and are listed in
  `Settings.secret_values()` for redaction. Never commit `.env` or `data/`.
- **Zero additional billing.** Never add a fallback from Subscription or Manual Chat to a paid API.
  Paid API mode stays behind `CORALFISH_ALLOW_PAID_API` (default false). A CLI call must stop on an
  API-key login, on extra (paid) usage, or when billing is unknown and unconfirmed; plan limits pause
  the workflow (`GatewayBlocked`), they are never retried.
- **Credentials belong to the vendors' tools.** Never read, copy, store or forward OAuth tokens,
  cookies or auth files (`~/.claude`, `~/.codex/auth.json`, `~/.gemini/oauth_creds.json`). Detect
  login only through the CLI's own status command or the selected auth *type*. No scraping,
  reverse-engineered APIs, cookie injection or browser automation.
- **Subprocesses:** `CLIProcess` only: argv lists (never `shell=True` or string commands), prompt on
  stdin, `clean_env()`, empty temp working directory, own process group. CLI built-in tools stay off,
  except for a coding task with a `repo.write` grant (ADR 0008): Codex then runs in the task's worktree
  under the `coralfish` permission profile (`codex_cli.coding_profile_args`; never `--sandbox`, which
  would replace it), or Claude Code runs there with `--restricted` and file tools only
  (`claude_code.coding_args`; never `--dangerously-skip-permissions`, `bypassPermissions` or `--add-dir`), and `services/worktree.py` checks and commits the result outside the sandbox. Git
  runs with argv lists, without the user's git config, and with hooks disabled.
  Test commands run only through `services/jobs.py` (human-named argv lists under `sandbox-exec`, no
  fallback when the sandbox is missing); agents choose a command name and, for experiments, typed values
  checked by `services/commands.py`, never a command line or environment. A running job is never
  restarted after a server restart: it becomes `interrupted`.
- **Compliance is code.** An adapter is enabled only when `compliance.py` says `allowed` for the
  deployment, with a source; changing a verdict needs the vendor's documentation and an update to
  `docs/provider-compatibility.md`. Gemini CLI is `unconfirmed` (disabled); Gemini runs through the
  Antigravity CLI as a subagent, which must keep `toolPermission: "strict"` and `useG1Credits: false`.
- **No real model calls in tests.** Use the Mock provider, mocked transports or `tests/fakes/`.
  Real-call checks (`scripts/verify_subscription.py`, `scripts/verify_live.py`) are run by a human,
  never in CI. Record results in the docs only after a real run, with version and date.
- Keep the server bound to loopback; there is no authentication.
- Do not mark Planned features as done in docs. Screenshots must come from real runs.

## Style

Python 3.12, Ruff (line length 120), type hints. TypeScript strict, ESLint, Prettier (width 110),
Tailwind utility classes, `@/` imports. UI text in English.
