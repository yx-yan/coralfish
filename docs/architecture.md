# Architecture

This document describes what is implemented in v0.1. Planned work is in [roadmap.md](roadmap.md).

## System overview

```mermaid
flowchart LR
  subgraph Browser
    UI["React app<br/>(chat, task board, approvals, files, memory)"]
  end
  subgraph Backend["FastAPI backend (one process, 127.0.0.1)"]
    API["REST API<br/>/api/projects/..."]
    SSE["SSE stream<br/>/events"]
    ENG["Workflow engine<br/>(persisted state machine)"]
    POL["Tool policy + executor<br/>(approval gate)"]
    MEM["Memory store"]
    REG["Provider registry"]
    BUS["Event bus"]
  end
  DB[("SQLite<br/>data/researchos.db")]
  WS[("Workspace folders<br/>data/workspaces/&lt;project&gt;/")]
  subgraph Providers
    MOCK["Mock (simulated)"]
    DS["DeepSeek API<br/>(default team)"]
    OAI["OpenAI API"]
    ANT["Anthropic API"]
    GEM["Gemini API"]
    COMP["OpenAI-compatible<br/>(e.g. Ollama, vLLM)"]
  end

  UI -- commands --> API
  SSE -- events --> UI
  API --> ENG
  ENG --> REG --> MOCK & DS & OAI & ANT & GEM & COMP
  ENG --> POL --> WS
  ENG --> MEM --> DB
  ENG --> DB
  API --> DB
  ENG --> BUS --> SSE
```

## Workflow state machine

```mermaid
stateDiagram-v2
  [*] --> planning: human submits a goal
  planning --> executing: manager's plan becomes task rows
  executing --> executing: next runnable task (dependency order)
  executing --> waiting_tool: task proposes a gated tool call
  waiting_tool --> executing: approve (file written) / reject (not written)
  waiting_tool --> executing: request changes (task re-runs with feedback)
  executing --> reviewing: all tasks completed
  reviewing --> synthesizing: reviewer's critique stored
  synthesizing --> awaiting_decision: manager proposes a decision
  awaiting_decision --> reporting: approve
  awaiting_decision --> planning: request changes (revision + 1)
  awaiting_decision --> closed: reject
  reporting --> done: report written to reports/
  executing --> paused: limit reached / human pauses
  paused --> executing: human resumes
  executing --> failed: model call failed after retries
  failed --> executing: human retries
```

`waiting_tool` and `awaiting_decision` are both stored as `workflow.status = "waiting_approval"`
with an `approvals` row in `pending`. Nothing runs while a workflow waits, so there is nothing to
lose on restart.

## Request flow for a goal

1. `POST /messages {mode: "goal"}` stores the human message and a `workflows` row, then starts a
   runner task for that workflow.
2. The runner loops: load the workflow, run the handler for its phase, commit, repeat. It stops
   when the workflow is no longer `running` (waiting, paused, failed, completed, cancelled).
3. Every model call goes through `Engine._call`, which checks the budget, creates a `streaming`
   message, streams deltas to the event bus, retries retryable errors, validates the JSON block and
   records a `model_calls` row (tokens and cost stay `NULL` when unknown).
4. A human decision (`POST /approvals/{id}/decision`) updates rows in one transaction and starts the
   runner again.
5. On startup, `Engine.recover()` marks half-streamed messages as interrupted, resets tasks whose
   model call was cut off, and restarts every workflow still marked `running`.

## Components

| Path | Responsibility |
| --- | --- |
| `backend/app/orchestration/engine.py` | State machine, agent calls, retries, budgets, approvals, chat routing |
| `backend/app/orchestration/prompts.py` | Per-purpose instructions, JSON schemas, reply parsing, untrusted-content wrapper |
| `backend/app/providers/` | One adapter per provider behind `ModelProvider.stream()`; Mock provider; price table |
| `backend/app/tools/__init__.py` | Tool catalogue, `ToolPolicy` (allow / approval / deny), `ToolExecutor` |
| `backend/app/services/workspace.py` | Confined file access per project |
| `backend/app/memory/__init__.py` | Memory rows and retrieval |
| `backend/app/api/routes.py` | REST endpoints and SSE |
| `backend/app/models/__init__.py` | SQLAlchemy models |
| `frontend/src/lib/events.ts` | SSE subscription; patches the query cache or invalidates queries |
| `frontend/src/pages/` | Dashboard, Group Chat, Task Board, Approvals, Agents, Files, Memory, Activity, Settings |

## Data model

| Table | Key fields |
| --- | --- |
| `projects` | name, mode (`mock`/`live`), live consent, default limits |
| `agents` | handle, role (`manager`/`researcher`/`reviewer`/`custom`), provider, model, system prompt, tools, max output tokens |
| `workflows` | goal, status, phase, revision, feedback, limits, iterations, tokens, cost, active seconds |
| `tasks` | key, title, description, assignee, status, priority, depends_on, acceptance criteria, input, output, output_data (findings, tool calls), attempts |
| `approvals` | kind (`decision`/`tool`), proposed action, reason, alternatives, expected outcome, risk, estimated cost, payload, status, note |
| `messages` | author, kind (plan, task_output, review, proposal, report, chat, event), content, status, simulated |
| `memory_items` | kind, status (`confirmed`/`agent_inferred`/`unverified`), source |
| `activity_events` | append-only log; task execution logs are the events with that task id |
| `model_calls` | provider, model, purpose, ok/error, tokens, cost, duration, simulated |

## Agent context

Each call receives the agent's own system prompt plus platform rules, the team roster, and only the
context its step needs: the goal, its task and acceptance criteria, outputs of the tasks it depends
on, relevant memory (labelled by verification status), human feedback, and any files the human
referenced (wrapped in `<untrusted>` tags). Agents do not see each other's system prompts.

## Chat routing

Messages in Chat mode are answered by the agents they @mention (up to three). Without a mention,
the Research Manager answers and may hand off once to a better-placed teammate. Chat is not a
workflow and creates no tasks.
