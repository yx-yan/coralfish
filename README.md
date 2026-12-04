# YanX ResearchOS

**Multiple Minds. One Mission. Human in Control.**

An open-source multi-agent workspace where AI agents collaborate, delegate tasks, share knowledge,
execute workflows, and request human approval.

![Group chat: the Research Manager has planned the work, two specialists have delivered, and the workflow is paused on a gated file write](docs/screenshots/chat.png)

> All screenshots are from a real run of this repository in Mock mode. Agent output in Mock mode is
> simulated and labelled as such.

## Overview

ResearchOS is a local web app that looks like a team chat. A **Research Manager** agent turns your
goal into structured tasks and assigns them to a **Research Specialist** and an **Engineer &
Reviewer**. They work, review each other, write notes into a shared project workspace, and stop to
ask you before anything important happens: writing a formal document, overwriting a file, or
committing to a research direction. Your decision is stored, and the workflow resumes, re-plans or
closes accordingly, even after a server restart.

Each agent can run on a different model provider: DeepSeek (the default team), OpenAI, Anthropic,
Google Gemini, or any OpenAI-compatible endpoint. A built-in **Mock mode** runs the whole workflow with no API key, so
anyone can try it for free.

The first use case is academic research, but nothing in the engine is specific to a field.

## Problem

Working with several AI assistants today means copying context between browser tabs, re-explaining
the project to each one, and remembering what was decided where. Fully autonomous agent loops go the
other way: they act without asking, and it is hard to see or stop what they do. ResearchOS keeps one
shared project state (tasks, files, memory, decisions) that every agent works from, and puts a human
approval gate, enforced by the backend, in front of every consequential action.

## Key features

- **Multi-agent group chat.** Streaming replies, @mentions, automatic hand-off by the manager,
  Markdown, code and LaTeX, timestamps and agent identity on every message.
- **Real task orchestration.** Plans become persisted task records with assignee, status, priority,
  dependencies, acceptance criteria, input, output and execution log, shown on a Kanban board.
- **Human-in-the-loop approvals.** Structured requests (requesting agent, related task, proposed
  action, reason, alternatives, expected outcome, risk, estimated cost). Approve, reject or request
  changes. Enforced in the backend, persisted, and resumable after restart.
- **Execution limits.** Maximum model calls, tokens, estimated cost, active time, retries and
  re-plans per workflow. Reaching a limit pauses the workflow safely; pause, resume, stop and retry
  are one click.
- **Shared workspace.** One folder per project (`context/`, `literature/`, `documents/`,
  `reports/`, `decisions/`, ...). Upload, browse, preview Markdown with maths, download. Path
  traversal and symbolic links are refused.
- **Shared memory.** Project context, findings, decisions, task results, open questions and lessons,
  each marked as confirmed by a human, agent inference, or unverified.
- **Provider-agnostic agents.** Role, prompt, provider, model, tools and output budget are per-agent
  settings.
- **Honest dashboard.** Tasks, approvals, model calls, tokens and estimated cost. Values a provider
  did not report are shown as *unavailable*, never as zero.

| Approval request | Task board | Dashboard |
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
  ENG --> REG["Provider registry"] --> P["Mock · DeepSeek · OpenAI<br/>Anthropic · Gemini · OpenAI-compatible"]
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
| Providers | official `openai` (also for DeepSeek and compatible APIs), `anthropic` and `google-genai` SDKs |
| Testing | Pytest, Vitest, Testing Library, Playwright |
| Tooling | Ruff, ESLint, Prettier, GitHub Actions, Docker Compose |

## Quick start

With Docker:

```bash
git clone https://github.com/yx-yan/research-os.git
cd research-os
cp .env.example .env
docker compose up --build
```

Open <http://127.0.0.1:8000>. The demo project is created on first start.

Without Docker (Python 3.12+, Node.js 22.22+):

```bash
scripts/setup.sh   # virtualenv, pinned Python packages, npm ci, .env
scripts/dev.sh     # API on 127.0.0.1:8000, web app on http://127.0.0.1:5173
```

## Demo mode

Every project starts in **Mock mode**: no API key, no network calls, no cost. The Mock provider
returns deterministic, clearly labelled synthetic output, so the full flow can be tried:

1. Open **Group Chat**, click **Use demo goal**, then **Start**.
2. Watch the manager plan, the specialists work, and the workflow pause on a gated file write.
3. Open **Approvals** and approve, reject or request changes.
4. Approve the final research decision. The report appears in **Files → reports/**.

The step-by-step script is in [examples/ev-aggregator-demo.md](examples/ev-aggregator-demo.md), and
[examples/api-walkthrough.sh](examples/api-walkthrough.sh) drives the same flow through the REST API.

## Model provider configuration

Add keys to `.env` (never committed), restart, then switch the project to **Live** in Settings. The
switch asks you to confirm that prompts and project content will be sent to cloud providers.

The default team runs on DeepSeek (`deepseek-v4-pro` for the manager and reviewer, `deepseek-flash`
for the researcher), so one key is enough:

```bash
DEEPSEEK_API_KEY=...
# optional, per agent:
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
GEMINI_API_KEY=...
OPENAI_COMPATIBLE_BASE_URL=http://localhost:11434/v1   # e.g. Ollama
OPENAI_COMPATIBLE_API_KEY=...
```

Check a provider with real (billed) calls: `backend/.venv/bin/python scripts/verify_live.py --workflow`.

Pick each agent's provider and model on the **Agents** page. Chat subscriptions (ChatGPT, Claude,
Gemini) do not include API credit, and driving their apps or CLIs from another program is not a
supported use under the vendors' current terms; see [docs/providers.md](docs/providers.md).

**Verification status:** DeepSeek was verified live on 2026-12-04: the full demo workflow
completed with real models (8 calls, 3 approval gates, about $0.10 at peak prices; details and the
problems the live runs uncovered are in [docs/providers.md](docs/providers.md#live-verification)).
The OpenAI, Anthropic and Gemini adapters are covered by mocked-transport tests only and have **not
yet been verified against the live APIs**.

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
- Shell execution is disabled. File access is confined to the project workspace (no `..`, no
  symlinks). Uploaded files are served as downloads only.
- External text (files, uploads) is passed to models as untrusted data.
- API keys stay on the server, are redacted from logs, and are git-ignored.

Full details: [docs/security.md](docs/security.md). Reporting: [SECURITY.md](SECURITY.md).

## Testing

```bash
scripts/check.sh          # Ruff, Pytest, ESLint, TypeScript, Prettier, Vitest, production build
scripts/check.sh --e2e    # plus Playwright end-to-end tests (desktop and mobile)
```

| Suite | Covers |
| --- | --- |
| `backend/tests` (Pytest, 62 tests) | full workflow in Mock mode; approve, reject and request changes for both gates; restart recovery; provider failure, retries and retry after failure; iteration, time and revision limits; pause, resume, cancel; project isolation; path traversal and symlinks; tool permissions; secrets in API and logs; Live-mode consent; chat routing; adapter tests against mocked transports |
| `frontend/src/**/*.test.ts(x)` (Vitest) | SSE cache updates, Markdown rendering without raw HTML, metric formatting |
| `frontend/e2e` (Playwright) | the demo flow through the UI, a rejected gated action, the mobile layout |

The Mock provider proves orchestration, state and UI behaviour. It does not prove that a real model
follows the output contract; that needs the live verification listed in the roadmap.

## Current limitations

- Single user, no authentication; local use only.
- Only DeepSeek has been verified with real API calls; OpenAI, Anthropic and Gemini have not.
- Tasks run one at a time; independent tasks are not yet parallel.
- Agents cannot read a file and act on it within one step; referenced files are included up front.
- Memory search is keyword based. PDF text extraction is not implemented.
- Token budgets are enforced only when the provider reports usage (Mock mode reports none).
- No database migrations yet.

## Roadmap

See [docs/roadmap.md](docs/roadmap.md). Next up: live verification of the other providers, parallel task
execution, native multi-turn tool use behind the same gate, semantic memory, authentication.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Coding agents should read [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE)
