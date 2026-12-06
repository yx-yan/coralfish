<p align="center">
  <img src="assets/logo.svg" width="96" alt="Coralfish logo" />
</p>

# Coralfish

**Multiple Minds. One Mission. Human in Control.**

An open-source multi-agent workspace where AI agents collaborate, delegate tasks, share knowledge,
execute workflows, and request human approval.

![The studio: agents on the left, their work as cards on the canvas, the team conversation on the right; the workflow is paused on a gated file write](docs/screenshots/chat.png)

> All screenshots are from a real run of this repository in Mock mode. Agent output in Mock mode is
> simulated and labelled as such.

## Overview

Coralfish is a local web app: each project opens in a studio with its agents on the left, a canvas
where their work lands as cards, and a conversation with the team on the right. A **Research Manager** agent turns your
goal into structured tasks and assigns them to a **Research Specialist** and an **Engineer &
Reviewer**. They work, review each other, write notes into a shared project workspace, and stop to
ask you before anything important happens: writing a formal document, overwriting a file, or
committing to a research direction. Your decision is stored, and the workflow resumes, re-plans or
closes accordingly, even after a server restart.

**Subscription-first: no API key needed.** Agents run on the official CLIs of the AI subscriptions
you already pay for (Claude Code, Codex CLI and Antigravity CLI for Gemini), started on your own machine
under the login you created with each CLI. A local **Agent Gateway** detects the CLIs, checks how
each call would be billed and stops before anything costs extra. Any agent whose CLI is not
available falls back to **Manual Chat**: you paste its prompt into the ChatGPT, Claude or Gemini web
app and import the answer, and the workflow continues. A **Mock mode** runs everything offline, and
paid APIs are an optional extension that is off by default.

The first use case is academic research, but nothing in the engine is specific to a field.

## Problem

Working with several AI assistants today means copying context between browser tabs, re-explaining
the project to each one, and remembering what was decided where. Fully autonomous agent loops go the
other way: they act without asking, and it is hard to see or stop what they do. Coralfish keeps one
shared project state (tasks, files, memory, decisions) that every agent works from, and puts a human
approval gate, enforced by the backend, in front of every consequential action.

## Key features

- **Subscription mode.** Each agent is assigned an official CLI (`claude -p`, `codex exec`,
  `gemini`) and a model alias. The gateway runs it as an async subprocess (argv list, prompt on stdin,
  empty temp folder, API keys stripped from its environment), parses the CLI's own JSON event stream,
  and shows sign-in, plan usage (or **Unknown**), extra-usage state, a verification probe and running
  sessions in Settings.
- **Zero additional billing.** Never switches to a paid API, refuses API-key logins, stops the moment
  extra paid usage is in use, and pauses the workflow (state saved) when a plan limit is reached,
  until you resume after the reset.
- **Manual Chat mode.** Waiting prompts show in the conversation drawer; you relay them through the official web apps
  and import the answers, which drive the same tasks, reviews and approvals. No scraping, cookies or
  browser automation.

- **A studio per project.** An agent sidebar with three status levels (a mark, a peek with progress,
  the full work log of one agent), a canvas where goals, tasks, files, approvals and runs land as
  cards you can move, group into boards and zoom, and a drawer with the team thread and one thread per
  agent: streaming replies, @mentions, Markdown, code and LaTeX. On a phone the sidebar becomes a strip,
  the canvas a card list and the drawer a bottom sheet.
- **Real task orchestration.** Plans become persisted task records with assignee, status, priority,
  dependencies, acceptance criteria, input, output and execution log, shown as cards on the canvas and
  as a list in Project settings.
- **Human-in-the-loop approvals.** Structured requests (requesting agent, related task, proposed
  action, reason, alternatives, expected outcome, risk, estimated cost). Approve, reject or request
  changes from the card on the canvas or the agent's work log. Enforced in the backend, persisted, and
  resumable after restart.
- **Execution limits.** Maximum model calls, tokens, estimated cost, active time, retries and
  re-plans per workflow. Reaching a limit pauses the workflow safely; pause, resume, stop and retry
  are one click.
- **A real folder per project.** Each project is a readable folder you can open in Finder, VS Code
  or git: `~/Coralfish/<name>/` by default, or `research/<name>/` inside one of your repositories
  ([ADR 0009](docs/decisions/0009-local-project-folders-and-canvas.md)). Agents write plain files into
  `notes/`, `literature/`, `data/`, `experiments/`, `reports/`, `documents/`, .... Upload, browse,
  preview Markdown with maths, download. Path traversal and symbolic links are refused.
- **Shared memory.** Project context, findings, decisions, task results, open questions and lessons,
  each marked as confirmed by a human, agent inference, or unverified.
- **Provider-agnostic agents.** Role, prompt, provider, model, tools and output budget are per-agent
  settings.
- **Honest usage.** Tasks, approvals, model calls, tokens and estimated cost (Project settings → Usage &
  workflows). Values a provider
  did not report are shown as *unavailable*, never as zero.
- **Workflow export.** One Markdown file per workflow, built only from stored records: plan, task
  outputs, the code, tests and experiment runs Coralfish observed, reviews, your decision, the report and
  every model call. Machine paths are hidden so it can be shared.

| Approval request | Tasks | Usage & workflows |
| --- | --- | --- |
| ![Approval](docs/screenshots/approval-decision.png) | ![Tasks](docs/screenshots/tasks.png) | ![Dashboard](docs/screenshots/dashboard.png) |

| Workspace file with LaTeX | Shared memory | Mobile |
| --- | --- | --- |
| ![Files](docs/screenshots/files.png) | ![Memory](docs/screenshots/memory.png) | ![Mobile](docs/screenshots/mobile-approvals.png) |

## Architecture

```mermaid
flowchart LR
  UI["React app"] -- REST --> API["FastAPI"]
  API -- SSE --> UI
  API --> ENG["Workflow engine<br/>(persisted state machine)"]
  ENG --> POL["Tool policy<br/>+ approval gate"] --> WS[("Project workspace")]
  ENG --> REG["Router<br/>(mode)"]
  REG --> GW["Local Agent Gateway"] --> CLI["claude -p · codex exec<br/>(your own login)"]
  REG --> MAN["Manual Chat"] -.-> WEB["ChatGPT / Claude / Gemini<br/>web apps"]
  REG --> MOCK["Mock"]
  REG -.-> API["Paid APIs<br/>(optional, off)"]
  ENG --> DB[("SQLite: tasks, approvals,<br/>messages, memory, usage")]
```

```mermaid
flowchart LR
  G[Goal] --> PL[Plan] --> EX[Execute tasks] --> RV[Peer review] --> SY[Proposal] --> D{Human decision}
  EX -. gated action .-> T{Human approval} -. approve / reject / changes .-> EX
  D -- approve --> R[Report]
  D -- request changes --> PL
  D -- reject --> C[Closed]
```

Orchestration is a small state machine persisted in SQLite rather than LangGraph; the reasons are
in [ADR 0001](docs/decisions/0001-custom-state-machine-instead-of-langgraph.md). Details:
[docs/architecture.md](docs/architecture.md).

## Tech stack

| Layer | Choice |
| --- | --- |
| Frontend | React 19, TypeScript, Vite 8, Tailwind CSS 4, TanStack Query, React Router, Lucide, react-markdown + KaTeX |
| Backend | Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 |
| Storage | SQLite (WAL) and a folder per project |
| Real time | Server-Sent Events |
| Agents | official CLIs via `asyncio` subprocesses: Claude Code (`claude -p`), Codex CLI (`codex exec`), Antigravity CLI for Gemini (`agy`), Gemini CLI (disabled); optional paid APIs via the official `openai`, `anthropic` and `google-genai` SDKs |
| Testing | Pytest, Vitest, Testing Library, Playwright |
| Tooling | Ruff, ESLint, Prettier, GitHub Actions, Docker Compose |

## Quick start

With Docker:

```bash
git clone https://github.com/yx-yan/coralfish.git
cd coralfish
cp .env.example .env
docker compose up --build
```

Open <http://127.0.0.1:8000>. The demo project is created on first start.

Without Docker (Python 3.12+, Node.js 22.22+):

```bash
scripts/setup.sh   # virtualenv, pinned Python packages, npm ci, .env
scripts/dev.sh     # API on 127.0.0.1:8000, web app on http://127.0.0.1:5173
```

As a macOS app (Apple silicon, macOS 14+, after `scripts/setup.sh`; needs the Xcode command line
tools):

```bash
make -C desktop/macos install   # builds the interface and Coralfish.app into ~/Applications
```

Coralfish.app opens the interface in its own window. It reuses a server already running on
127.0.0.1:8000, or starts one from this repository through a login shell, so the vendor CLIs on your
`PATH` are found; quitting stops only a server it started. The number of approvals and manual prompts
waiting shows on the Dock icon. Exports go to Downloads. Server output:
`~/Library/Logs/Coralfish/server.log`. Run the same command again after pulling changes.

## Demo mode

New projects start in **Mock mode** (change with `CORALFISH_DEFAULT_MODE`): no account, no network
calls, no cost. The Mock provider
returns deterministic, clearly labelled synthetic output, so the full flow can be tried:

1. Open the **Demo** project, turn on **Goal** in the conversation drawer, type a goal (for example the
   one in the demo script below) and send it.
2. Watch the manager plan, the specialists work, and the workflow pause on a gated file write: its
   card on the canvas waits for you.
3. Approve or reject on the card, or click its title for the whole request, a note and **Request
   changes**.
4. Approve the final research decision. The report appears on the canvas and in **Files → reports/**.

The step-by-step script is in [examples/ev-aggregator-demo.md](examples/ev-aggregator-demo.md), and
[examples/api-walkthrough.sh](examples/api-walkthrough.sh) drives the same flow through the REST API.

## Subscription mode (no API key)

1. Install and sign in with the vendor's own CLI, as you normally would:
   - Claude: install [Claude Code](https://code.claude.com), run `claude` and sign in with your
     Claude account.
   - ChatGPT: `npm install -g @openai/codex`, then `codex login` and choose **Sign in with ChatGPT**.
   - Gemini: install the [Antigravity CLI](https://antigravity.google/docs/getting-started)
     (`agy`) and sign in with your Google account. (Gemini CLI no longer serves Google One plans and
     stays disabled.)
2. Open **Settings → Agent Gateway**, check that the CLI is detected and signed in with a
   subscription, and click **Run verification probe** (one tiny real call). If the CLI cannot tell
   whether extra paid usage is on, confirm that in the same panel.
3. Switch the project to **Subscription** and pick a CLI (and optional model alias such as `sonnet`)
   for each agent on the **Agents** page.

Verify from the command line, with real calls under your plan:

```bash
backend/.venv/bin/python scripts/verify_subscription.py              # detect + probe
backend/.venv/bin/python scripts/verify_subscription.py --workflow   # full demo workflow
```

**Verification status (2026-12-04):** Claude Code 2.1.335 passed the probe and the full demo
workflow on a `claude.ai` subscription login with no API key (8 calls, 0 failures, 136 s; the
reviewer caught a sign error in the engineer's reward function and asked for revision). Codex CLI
0.174.0 passed the probe and the full demo workflow on a ChatGPT login (7 calls, 0 failures, 149 s).
The default cross-vendor team (manager on Claude Code, researcher on Antigravity CLI for Gemini,
engineer on Codex) completed the full workflow on all three subscriptions (8 calls, 0 failures, 150 s;
`--cli team`). Vendor terms, CLI flags and
results: [docs/provider-compatibility.md](docs/provider-compatibility.md).

Coralfish is for personal use on your own machine. It never reads or stores your logins, and the
subscription adapters switch off in any shared deployment.

## Manual Chat mode

Switch the project to **Manual Chat** (or let Subscription mode fall back for an agent whose CLI is
not enabled). The conversation drawer shows how many prompts wait; **Open** shows each step's complete
prompt: copy it into a new chat in
the suggested web app, paste the whole answer back and click **Import reply**. The workflow
continues automatically; an answer without the required JSON block is rejected and the prompt goes
back to the list.

## Paid API mode (optional)

Off by default. Set `CORALFISH_ALLOW_PAID_API=true` and add keys to `.env` (DeepSeek, OpenAI,
Anthropic, Gemini or any OpenAI-compatible endpoint) only if you want per-token APIs; switching a
project to it asks for explicit consent. DeepSeek was verified live on 2026-12-04
([docs/providers.md](docs/providers.md#live-verification)).

## Human-in-the-loop workflow

| Gate | Triggered when | Approve | Reject | Request changes |
| --- | --- | --- | --- | --- |
| Gated action | An agent proposes writing to `documents/`, overwriting a file, or `workspace.write_file` | The backend performs exactly the approved call | The call is never executed; the task continues without it | The task re-runs with your note |
| Research decision | The manager synthesises the team's results into a recommendation | A report is generated; the decision is saved to memory and `decisions/` | The workflow closes; nothing further runs | The workflow re-plans as a new revision |

Pending approvals survive restarts. While a workflow waits, no step is running, so there is nothing
to lose.

## Security model

- Binds to `127.0.0.1`; refuses public interfaces. No authentication yet: do not expose it.
- Approvals and tool permissions are enforced in the backend; prompts cannot grant permissions.
- Shell execution is disabled. File access is confined to the project folder (no `..`, no
  symlinks). A project inside a repository writes only below its own `research/<name>/` folder.
  Uploaded files are served as downloads only.
- External text (files, uploads) is passed to models as untrusted data.
- API keys stay on the server, are redacted from logs, and are git-ignored. Subscription CLIs get an
  environment without them; Coralfish never reads OAuth tokens or cookies.

Full details: [docs/security.md](docs/security.md). Reporting: [SECURITY.md](SECURITY.md).

## Testing

```bash
scripts/check.sh          # Ruff, Pytest, ESLint, TypeScript, Prettier, Vitest, production build
scripts/check.sh --e2e    # plus Playwright end-to-end tests (desktop and mobile)
```

| Suite | Covers |
| --- | --- |
| `backend/tests` (Pytest, 100 tests) | Agent Gateway against a fake CLI subprocess (argv safety, key stripping, event parsing, billing guard, plan-limit pause and resume, kill on pause, probe and enablement rules, Manual Chat fallback); Manual Chat mode end to end; full workflow in Mock mode; approve, reject and request changes for both gates; restart recovery; provider failure, retries and retry after failure; iteration, time and revision limits; pause, resume, cancel; project isolation; path traversal and symlinks; tool permissions; secrets in API and logs; paid API off by default, opt-in and consent; chat routing; adapter tests against mocked transports |
| `frontend/src/**/*.test.ts(x)` (Vitest) | SSE cache updates, Markdown rendering without raw HTML, metric formatting |
| `frontend/e2e` (Playwright) | the demo flow through the UI, a rejected gated action, Manual Chat import, the mobile layout |

The Mock provider proves orchestration, state and UI behaviour. It does not prove that a real model
follows the output contract; that needs the live verification listed in the roadmap.

## Current limitations

- Single user, no authentication; local use only.
- Claude Code, Codex CLI and Antigravity CLI are verified in Subscription mode; Gemini CLI is
  disabled by policy. Antigravity runs as a subagent with all its tools denied.
- Plan limits are shared with your other use of the same subscription; the Codex CLI does not report
  remaining usage, so it shows as Unknown.
- Independent tasks on different agents run in parallel (up to `max_parallel_tasks`, default 3);
  a task on a Manual Chat agent runs alone.
- Agents can read an attached repository over several rounds. Coding tasks (Codex CLI or Claude Code) write code
  on their own branch in a git worktree. Tests and experiments run only as commands the human named,
  in a macOS sandbox (`sandbox-exec`), one at a time; on Linux they do not run (ADR 0008 step 4).
  Other referenced files are included up front.
- Memory search is keyword based. PDF text extraction is not implemented.
- Token budgets are enforced only when the provider reports usage (Mock mode reports none).

## Roadmap

See [docs/roadmap.md](docs/roadmap.md). Next up: Local Model Mode with Ollama, parallel tasks,
PDF text extraction, and multi-step tool use.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Coding agents should read [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE)
