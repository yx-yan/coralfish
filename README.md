<p align="center">
  <img src="assets/logo.svg" width="96" alt="Coralfish logo" />
</p>

# Coralfish

**A team of AI agents that works in a folder on your Mac, on the subscriptions you already pay for,
and asks you before anything that matters.**

Give a project a goal. A manager agent plans it, hands tasks to specialists running on Claude Code,
Codex and Gemini, has their work reviewed, and brings you a recommendation. Every file they write is a
plain file in the project folder; every consequential step waits for your approval, enforced in the
backend rather than asked for in a prompt.

![Demo: a goal is sent, the manager plans and two agents work in parallel, a gated file write waits for approval, the research decision is approved with a note, and the report opens from the project folder](docs/screenshots/demo.gif)

> The demo and all screenshots come from a real run of this repository in Mock mode, where agent
> output is simulated and labelled as such (the demo plays at 2x; `scripts/demo-video.sh` records it).

![The studio: agents on the left, their work as cards on the canvas, the team conversation on the right; the workflow is paused on a gated file write](docs/screenshots/chat.png)

**Contents:** [Why](#why-coralfish) · [Features](#features) · [Quick start](#quick-start) ·
[Modes](#subscription-mode-no-api-key) · [Architecture](#architecture) · [Security](#security-model) ·
[Testing](#testing) · [Limitations](#current-limitations)

## Why Coralfish

Working with several AI assistants usually means copying context between browser tabs, explaining the
project again to each one, and remembering what was decided where. Fully autonomous agent loops go the
other way: they act without asking, and it is hard to see or stop what they do.

Coralfish sits between the two:

| | Separate chat apps | Autonomous agent loops | Coralfish |
| --- | --- | --- | --- |
| Shared project state | You copy it by hand | Inside the loop | Tasks, files, memory and decisions every agent works from |
| Who decides | You, in every tab | The agents | Agents propose; consequential actions wait for you, enforced in code |
| Where the work lives | Chat histories | A sandbox or a vendor's cloud | A readable folder on your machine, and git branches for code |
| What it costs | Your subscriptions | Usually per-token API billing | Your subscriptions; it stops before anything would cost extra |

The name: a coral reef is built by many small polyps, a little at a time. The agents are the polyps;
the project folder and its canvas are the reef. The first use case is academic research, but nothing in
the engine is specific to a field.

## Features

**Your subscriptions, no surprise bill**

- **Subscription mode.** Each agent runs on an official CLI (`claude -p`, `codex exec`, `agy`) under
  the login you created with it. A local **Agent Gateway** runs each call as a subprocess (argv list,
  prompt on stdin, empty temp folder, API keys stripped), parses the CLI's own event stream, and shows
  sign-in, plan usage (or **Unknown**), extra-usage state and a verification probe.
- **Zero additional billing.** Never switches to a paid API, refuses API-key logins, stops the moment
  extra paid usage is in use, and pauses the workflow (state saved) at a plan limit until you resume.
- **Manual Chat.** An agent whose CLI is not available hands you its prompt instead; you relay it
  through the ChatGPT, Claude or Gemini web app and import the answer. No scraping, cookies or browser
  automation. **Mock mode** runs everything offline; paid APIs are an optional extension, off by default.

**You stay in control**

- **Approvals enforced in the backend.** Structured requests (agent, task, proposed action, reason,
  alternatives, expected outcome, risk, cost). Approve, reject or request changes from the card on the
  canvas or the agent's work log. Persisted, and resumable after a restart.
- **A permission ceiling you set.** Reading an attached repository, writing code, running tests and
  experiments are capabilities you allow per project (`off`, `ask`, `delegate`); the manager can only
  request them inside that ceiling.
- **Execution limits.** Model calls, tokens, estimated cost, active time, retries and re-plans per
  workflow. A limit pauses the workflow safely; pause, resume, stop and retry are one click.

**A studio per project**

- **Agents in a sidebar** with three levels of status: a mark that shows working or needs you, a peek
  with progress, and the full work log of one agent (files read, diffs, tests, the step waiting for you).
- **A canvas** where goals, tasks, files, approvals and runs land as cards you can move, group into
  boards and zoom. Live cursors show only what an agent is actually working on.
- **A conversation drawer** with the team thread and one thread per agent: streaming replies,
  @mentions, Markdown, code and LaTeX, references to project files.
- **Your own team.** Any number of agents, each with its own CLI, model, effort, tools and
  instructions; switch a model in place, archive and restore. The manager may propose extra agents for
  a goal; they join only after you tick them, and leave when the workflow ends unless you keep them.
- **Light and dark, desktop and phone.** On a phone the sidebar becomes a strip, the canvas a card
  list and the drawer a bottom sheet. A macOS app wraps it in its own window with a Dock badge.

**Real work, honestly recorded**

- **A real folder per project**, readable in Finder, VS Code or git: `~/Coralfish/<name>/` or
  `research/<name>/` inside one of your repositories ([ADR 0009](docs/decisions/0009-local-project-folders-and-canvas.md)).
- **Code and experiments** ([ADR 0008](docs/decisions/0008-repository-access-coding-and-experiments.md)).
  Agents read an attached repository read-only, write code on their own branch in a git worktree
  (Codex or Claude Code), and run only the test and experiment commands you named, in a macOS sandbox
  with no network. Coralfish never merges; you do, with git.
- **Papers as PDFs.** Upload a PDF and agents read its text with page markers, so they can cite
  pages; the Files sheet previews the same text.
- **Shared memory.** Project context, findings, decisions and lessons, each marked as confirmed by
  you, agent inference, or unverified.
- **Honest usage and export.** Calls, tokens and estimated cost; values a provider did not report are
  shown as *unavailable*, never as zero. One Markdown file per workflow, built only from stored records,
  with machine paths hidden so it can be shared.

| Approval request | Tasks | Usage & workflows |
| --- | --- | --- |
| ![Approval](docs/screenshots/approval-decision.png) | ![Tasks](docs/screenshots/tasks.png) | ![Usage](docs/screenshots/dashboard.png) |

| Project file with LaTeX | Shared memory | Phone |
| --- | --- | --- |
| ![Files](docs/screenshots/files.png) | ![Memory](docs/screenshots/memory.png) | ![Phone](docs/screenshots/mobile-approvals.png) |

## Quick start

With Docker:

```bash
git clone https://github.com/yx-yan/coralfish.git
cd coralfish
cp .env.example .env
docker compose up --build
```

Open <http://127.0.0.1:8000>. A demo project is created on first start.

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
calls, no cost. The Mock provider returns deterministic, clearly labelled synthetic output, so the full
flow can be tried:

1. Open the **Demo** project, turn on **Goal** in the conversation drawer, click **Use the demo goal**
   and send it.
2. Watch the manager plan, the specialists work, and the workflow pause on a gated file write: its
   card on the canvas waits for you.
3. Approve or reject on the card, or click its title for the whole request, a note and **Request
   changes**.
4. Approve the final research decision. The report appears on the canvas and in **Files → reports/**.

The step-by-step script is in [examples/ev-aggregator-demo.md](examples/ev-aggregator-demo.md), and
[examples/api-walkthrough.sh](examples/api-walkthrough.sh) drives the same flow through the REST API.

## Architecture

```mermaid
flowchart LR
  UI["React app"] -- REST --> API["FastAPI"]
  API -- SSE --> UI
  API --> ENG["Workflow engine<br/>(persisted state machine)"]
  ENG --> POL["Tool policy<br/>+ approval gate"] --> WS[("Project folder")]
  ENG --> REG["Router<br/>(mode)"]
  REG --> GW["Local Agent Gateway"] --> CLI["claude -p · codex exec · agy<br/>(your own login)"]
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
| Frontend | React 19, TypeScript, Vite 8, Tailwind CSS 4, TanStack Query, React Router, react-markdown + KaTeX; the canvas is plain DOM with CSS transforms (no canvas library) |
| Backend | Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic |
| Storage | SQLite (WAL) and a folder per project (`canvas.json` holds the canvas) |
| Real time | Server-Sent Events |
| Agents | official CLIs via `asyncio` subprocesses: Claude Code (`claude -p`), Codex CLI (`codex exec`), Antigravity CLI for Gemini (`agy`), Gemini CLI (disabled); optional paid APIs via the official `openai`, `anthropic` and `google-genai` SDKs |
| Testing | Pytest, Vitest, Testing Library, Playwright |
| Tooling | Ruff, ESLint, Prettier, GitHub Actions, Docker Compose; a Swift (WKWebView) macOS app |

## Subscription mode (no API key)

1. Install and sign in with the vendor's own CLI, as you normally would:
   - Claude: install [Claude Code](https://code.claude.com), run `claude` and sign in with your
     Claude account.
   - ChatGPT: `npm install -g @openai/codex`, then `codex login` and choose **Sign in with ChatGPT**.
   - Gemini: install the [Antigravity CLI](https://antigravity.google/docs/getting-started)
     (`agy`) and sign in with your Google account. (Gemini CLI no longer serves Google One plans and
     stays disabled.)
2. **Get started** on the Projects page shows each CLI's next step (install, sign in, verify). Click
   **Verify** (or **Engines** at the top) and **Run verification probe** (one tiny real call). If the
   CLI cannot tell whether extra paid usage is on, confirm that in the same panel.
3. Create a project with **Runs on: Your subscriptions** (the default once a CLI is ready). Agents of
   the default team whose CLI is not set up on your Mac move to one that is. For an existing project,
   switch to **Subscription** in Project settings → General. Pick a CLI and model per agent in its sheet
   (the pencil next to it in the sidebar), or switch the model in place from the conversation drawer.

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
`--cli team`). A coding run on a real thesis repository (2026-12-05) had Claude Code write a function
and two tests on its branch, Coralfish run the suite in the sandbox (92 passed), and two short PPO
training runs report numbers that match their output files. Vendor terms, CLI flags and results:
[docs/provider-compatibility.md](docs/provider-compatibility.md).

Coralfish is for personal use on your own machine. It never reads or stores your logins, and the
subscription adapters switch off in any shared deployment.

## Manual Chat mode

Switch the project to **Manual Chat** (or let Subscription mode fall back for an agent whose CLI is
not enabled). The conversation drawer shows how many prompts wait; **Open** shows each step's complete
prompt: copy it into a new chat in the suggested web app, paste the whole answer back and click
**Import reply**. The workflow continues automatically; an answer without the required JSON block is
rejected and the prompt stays open.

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
| Permission request | A task needs a capability set to `ask` (read the repository, write code, run tests or an experiment) | The task gets exactly that grant | The task runs without it | — |
| New agents | The manager proposes agents for a goal | Only the agents you tick join, for this workflow | Nobody joins | — |

Pending approvals survive restarts. While a workflow waits, no step is running, so there is nothing
to lose.

## Security model

- Binds to `127.0.0.1`; refuses public interfaces. No authentication yet: do not expose it.
- Approvals and tool permissions are enforced in the backend; prompts cannot grant permissions.
- No shell tool. File access is confined to the project folder (no `..`, no symlinks); an attached
  repository is read-only, and code is written only in a task's own worktree, checked and committed by
  Coralfish outside the agent. Tests and experiments run only as commands you named, under
  `sandbox-exec` with no network. Uploaded files are served as downloads only.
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
| `backend/tests` (Pytest, 257 tests) | Agent Gateway against a fake CLI subprocess (argv safety, key stripping, event parsing, billing guard, plan-limit pause and resume, kill on pause, probe and enablement rules, Manual Chat fallback); Manual Chat mode end to end; full workflow in Mock mode; approve, reject and request changes for both gates; restart recovery; provider failure, retries and retry after failure; iteration, time and revision limits; pause, resume, cancel; project isolation; path traversal and symlinks; tool permissions; secrets in API and logs; paid API off by default, opt-in and consent; chat routing; adapter tests against mocked transports; repository access, worktrees, the job sandbox and permission grants; project folders and the canvas file; agent archive, model allowlist and Manager self-staffing; database migrations |
| `frontend/src/**/*.test.ts(x)` (Vitest) | SSE cache updates, Markdown without raw HTML, canvas geometry and stale-edit replay, the drawer, sheets (focus, Escape, stacking), status phrases, metric formatting |
| `frontend/e2e` (Playwright) | the demo flow through the studio, a rejected gated action, Manual Chat import, projects in both placements, the canvas, Agent focus, agent management and staffing, settings, files and code, permissions, an attached repository, the phone layout, old addresses |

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
- Memory search is keyword based. PDFs are read through their text layer (no OCR), so a scanned PDF
  reaches agents as a note asking for a text version.
- Token budgets are enforced only when the provider reports usage (Mock mode reports none).

## Roadmap

See [docs/roadmap.md](docs/roadmap.md). Next up: Local Model Mode with Ollama, multi-step tool use
beyond repository reads, semantic memory search, and parallel experiment runs.
The redesign behind the current interface is recorded in [docs/redesign-v2.md](docs/redesign-v2.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Coding agents should read [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE)
