# Architecture

This document describes what is implemented. Planned work is in [roadmap.md](roadmap.md). The
subscription-first design is recorded in [ADR 0007](decisions/0007-subscription-first-cli-gateway.md);
vendor findings and test results are in [provider-compatibility.md](provider-compatibility.md).

## System overview

```mermaid
flowchart LR
  subgraph Browser
    UI["React app<br/>(studio: agents, canvas, conversation;<br/>approvals, files, memory)"]
  end
  subgraph Backend["FastAPI backend (one process, 127.0.0.1)"]
    API["REST API<br/>/api/projects/..."]
    SSE["SSE stream<br/>/events"]
    ENG["Workflow engine<br/>(persisted state machine)"]
    POL["Tool policy + executor<br/>(approval gate)"]
    MEM["Memory store"]
    REG["Router<br/>(mode → backend)"]
    GW["Local Agent Gateway<br/>(detect, billing guard,<br/>subprocesses)"]
    MAN["Manual Chat prompts"]
    BUS["Event bus"]
  end
  DB[("SQLite<br/>data/coralfish.db")]
  WS[("Project folders<br/>~/Coralfish/&lt;slug&gt;/ or &lt;repo&gt;/research/&lt;slug&gt;/")]
  subgraph CLIs["Official CLIs, user's own login"]
    CC["claude -p"]
    CX["codex exec"]
    AG["agy (Antigravity)"]
    GC["gemini (disabled)"]
  end
  WEB["Official web apps<br/>(human copies and pastes)"]
  MOCK["Mock (simulated)"]
  API_["Paid APIs<br/>(optional, off)"]

  UI -- commands --> API
  SSE -- events --> UI
  API --> ENG
  ENG --> REG
  REG -- subscription --> GW --> CC & CX & AG & GC
  REG -- manual / fallback --> MAN -.-> WEB
  REG -- mock --> MOCK
  REG -. live, opt-in .-> API_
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
  executing --> executing: next runnable tasks (dependency order, in parallel on different agents)
  executing --> waiting_tool: task proposes a gated tool call
  waiting_tool --> executing: approve (file written) / reject (not written)
  waiting_tool --> executing: request changes (task re-runs with feedback)
  executing --> reviewing: all tasks completed
  reviewing --> executing: a review says "revise" (automatic rework, at most max_review_rounds)
  reviewing --> synthesizing: every task reviewed by someone other than its author
  reviewing --> judging: autopilot on (ADR 0012)
  judging --> planning: goal not met (revision + 1, at most autopilot_rounds)
  judging --> synthesizing: done, no progress, or rounds used up
  synthesizing --> awaiting_decision: manager proposes a decision
  awaiting_decision --> reporting: approve
  awaiting_decision --> planning: request changes (revision + 1)
  awaiting_decision --> closed: reject
  reporting --> done: report written to reports/
  executing --> waiting_input: Manual Chat prompt (mode or fallback)
  waiting_input --> executing: human imports the answer
  executing --> paused: limit reached / plan limit / extra usage / human pauses
  paused --> executing: human resumes
  executing --> failed: model call failed after retries
  failed --> executing: human retries
```

`waiting_tool` and `awaiting_decision` are both stored as `workflow.status = "waiting_approval"`
with an `approvals` row in `pending`. Nothing runs while a workflow waits, so there is nothing to
lose on restart.

**Parallel tasks.** Each pass of `executing` takes every task whose dependencies are completed
(resumed ones first) and runs a batch of them at once: one per agent, at most `max_parallel_tasks`
(a workflow limit, default 3). A task on a Manual Chat agent, or any task in Manual Chat mode, runs
alone, since only one manual reply is awaited at a time. A task that waits (a gated tool call, a
permission, its experiment runs) only changes its own status; the workflow becomes
`waiting_approval` or `waiting_job` when no task can run, and an approval or a finished run sets it
running again. In a batch, siblings finish and save their results even when one fails; then the most
serious outcome decides (a pause or cancel, a failed task, a limit, a manual reply). A model call
reserves its place in the call limit when it starts, so parallel calls cannot overrun it.

## Request flow for a goal

1. `POST /messages {mode: "goal"}` stores the human message and a `workflows` row, then starts a
   runner task for that workflow.
2. The runner loops: load the workflow, run the handler for its phase, commit, repeat. It stops
   when the workflow is no longer `running` (waiting, paused, failed, completed, cancelled).
3. Every model call goes through `Engine._call`. It asks the router where the call goes for the
   project's mode, checks the budget, creates a `streaming` message, streams deltas to the event
   bus, retries retryable errors, validates the JSON block and records a `model_calls` row with its
   billing route (`subscription`, `manual`, `simulated`, `api`) and the CLI session id (tokens stay
   `NULL` when unknown). A Manual Chat call instead creates a `manual_requests` row and the workflow
   waits (`waiting_input`); a call the gateway blocks pauses the workflow (`paused`).
4. A human decision (`POST /approvals/{id}/decision`) updates rows in one transaction and starts the
   runner again.
5. On startup, `Engine.recover()` marks half-streamed messages as interrupted, resets tasks whose
   model call was cut off, and restarts every workflow still marked `running`.

## Components

| Path | Responsibility |
| --- | --- |
| `backend/app/orchestration/engine.py` | `Engine`: the state machine's runner, public operations, shared helpers; composed from the mixins below |
| `backend/app/orchestration/phases.py` | Phase handlers for synthesis and the report; `PhasesMixin` combines the four below |
| `backend/app/orchestration/planning.py` | The manager's plan, permission grants, what the planner sees of the repository and folder |
| `backend/app/orchestration/execution.py` | Tasks in parallel batches, one task's agent call, repository read rounds, tool calls |
| `backend/app/orchestration/coding.py` | Coding tasks: worktree setup, the post-run code check and commit, allowlisted tests |
| `backend/app/orchestration/review.py` | Peer review assignments, the evidence reviewers see, automatic rework |
| `backend/app/orchestration/calls.py` | The single place where models are called; usage records, budgets, retries, stream timeouts |
| `backend/app/orchestration/approvals.py` | Human decisions on gated tool calls and research directions |
| `backend/app/orchestration/chat.py` | Chat outside a workflow: @mentions and manager hand-off |
| `backend/app/orchestration/manual.py` | Manual Chat: prompts relayed through web apps and imported replies |
| `backend/app/orchestration/common.py`, `text.py` | Exceptions and constants; context budgets between agents |
| `backend/app/orchestration/prompts.py` | Per-purpose instructions, JSON schemas, reply parsing, untrusted-content wrapper |
| `backend/app/providers/` | `ModelProvider` interface, router (`registry.py`), Mock provider, optional paid API adapters, price table |
| `backend/app/gateway/` | Local Agent Gateway: `process.py` (async subprocesses), `claude_code.py`, `codex_cli.py`, `gemini_cli.py`, `compliance.py` (vendor verdicts), `gateway.py` (detection, enablement, billing guard, quota, probes, sessions) |
| `backend/app/tools/__init__.py` | Tool catalogue, `ToolPolicy` (allow / approval / deny), `ToolExecutor` |
| `backend/app/services/workspace.py` | Confined file access per project |
| `backend/app/services/projects.py` | Project folders (ADR 0009): slugs, refused targets, layout, README sync, old workspaces, reveal |
| `backend/app/services/repo.py` | `RepoView`: read-only, confined view of an attached git repository |
| `backend/app/memory/__init__.py` | Memory rows and retrieval |
| `backend/app/api/routes.py` | Mounts one router per area under `/api` (projects, agents, canvas, workflows, code_runs, files, memory with SSE, gateway); `deps.py` holds the shared dependency and lookups |
| `backend/app/models/__init__.py` | SQLAlchemy models |
| `frontend/src/lib/events.ts` | SSE subscription; patches the query cache or invalidates queries |
| `frontend/src/app/` | The screens ([redesign-v2.md](redesign-v2.md)): Projects home and New project sheet, the studio (`StudioShell`: agent sidebar, canvas, conversation drawer; on a phone a strip, a card list and a bottom sheet), Agent focus (one agent's work log), and sheets for agents, files, code and runs, Manual Chat, approvals and Project settings |
| `frontend/src/app/panels/` | The bodies of those sheets, moved from the first UI: settings sections (modes, Agent Gateway, permissions, repository, limits), usage and workflows, tasks, memory, activity, files, code and runs, Manual Chat |
| `frontend/src/ui/`, `frontend/src/theme/` | Primitives (AgentMark, Button, Chip, Sheet, Popover, Peek) and design tokens for light and dark |

## Data model

| Table | Key fields |
| --- | --- |
| `projects` | name, mode (`subscription`/`manual`/`mock`/`live`; `local` planned), paid-API consent, default limits, attached repository path (read-only), permission ceiling |
| `agents` | handle, role (`manager`/`researcher`/`reviewer`/`custom`), CLI (`claude_code`/`codex_cli`/`gemini_cli`/`manual`), CLI model alias, API provider and model (paid API mode only), system prompt, tools, max output tokens |
| `workflows` | goal, status, phase, revision, feedback, limits, iterations, tokens, cost, active seconds |
| `tasks` | key, title, description, assignee, status, priority, depends_on, acceptance criteria, input (including repository read rounds), output, output_data (findings, tool calls), grants (permissions), attempts |
| `approvals` | kind (`decision`/`tool`/`grant`), proposed action, reason, alternatives, expected outcome, risk, estimated cost, payload, status, note |
| `messages` | author, kind (plan, task_output, read_request, review, proposal, report, chat, event), content, status, simulated |
| `memory_items` | kind, status (`confirmed`/`agent_inferred`/`unverified`), source |
| `activity_events` | append-only log; task execution logs are the events with that task id |
| `model_calls` | provider, model, purpose, ok/error, tokens, cost, duration, simulated, billing route, CLI session id |
| `manual_requests` | workflow, task, agent, purpose, target web app, reason, prompt, status (`pending`/`answered`/`consumed`/`invalid`/`cancelled`), reply, error |

Gateway state that is not project data (last plan state per CLI, probe results, the user's
extra-usage confirmation) is kept in `data/gateway.json`.


The schema is managed by Alembic (`app/migrations`, applied at startup by `app/migrate.py`). Before
a migration changes an existing database, a copy goes to `data/backups/` (the latest five are kept).
Migrations run with foreign keys off, because SQLite changes a column by rebuilding its table and
dropping a parent table with foreign keys on would cascade-delete its children; a foreign key check
runs before the migration commits.

## Agent context

Each call receives the agent's own system prompt plus platform rules, the team roster, and only the
context its step needs: the goal, its task and acceptance criteria, outputs of the tasks it depends
on, relevant memory (labelled by verification status), human feedback, and any files the human
referenced (wrapped in `<untrusted>` tags). Agents do not see each other's system prompts.

Work passed between agents uses a character budget, not a fixed cut per output: 24,000 characters
for the tasks a task depends on, 60,000 for each reviewer (who also gets each task's acceptance
criteria) and 12,000 for the reviews in the manager's proposal. Outputs that fit are passed whole;
over budget, the longest ones are cut to a fair share and end with
`[truncated by Coralfish: showing X of Y characters]`, and the prompt tells the reader that such a
cut is not a defect in the work.

## Project folders

Each project is a readable folder ([ADR 0009](decisions/0009-local-project-folders-and-canvas.md)):

- **Placement.** `own`: `<CORALFISH_PROJECTS_DIR>/<slug>/` (default `~/Coralfish`). `repo`:
  `<repo>/research/<slug>/` inside a repository that becomes the project's attached repository and
  cannot be detached. The slug (lowercase letters, digits, hyphens) is chosen at creation and never
  changes. A folder may not be inside `.git/`, the Coralfish checkout or its data folder, or be the
  home folder, and an existing folder must be empty. For `repo` placement no symlink may lead out of
  `research/`; this is checked at creation and again before each use.
- **Layout.** `README.md` (rewritten after a rename only while it is still what Coralfish wrote),
  `canvas.json` (canvas layout), `.coralfish/project.json` (the project id, used to relink a moved
  folder), and `context/ literature/ notes/ data/ experiments/ figures/ reports/ documents/
  decisions/`. `Workspace` refuses every write or delete of `canvas.json` and `.coralfish/`.
- **Missing folders** are reported (409) and never recreated; `POST /folder/relink` accepts a moved
  folder only when its marker names the project.
- **Projects from before ADR 0009** keep working from `<data dir>/workspaces/<id>/` (`folder_path`
  is null). `POST /folder/move` copies them to a new folder and leaves the old one;
  `GET /legacy-workspaces` lists old folders as `in_use`, `moved` or `orphan`, and
  `DELETE /legacy-workspaces/<name>?confirm=<name>` removes one that is moved or orphaned.
- **Reveal.** `POST /folder/reveal` opens the stored path in Finder (`open -R`) or VS Code
  (`open -a "Visual Studio Code"`), with argv lists only.

The database stays in the data folder and holds the history (chat, tasks, approvals, usage).

For the v2 Projects home, `GET /projects/overview` returns per project what needs the human (pending
approvals and Manual prompts), the latest workflow and the root canvas outline (positions and kinds
only), and `GET /projects/folder-preview` says where `POST /projects` would create a folder, or why it
would refuse, without creating anything.

**Threads and agent status (v2 studio).** Every message has a `thread`: `team` (the group conversation
and every workflow message) or an agent id for a direct conversation, where only that agent answers,
from that thread's history; goals always go to the team. `GET /projects/{pid}/agents/status` derives
each enabled agent's level 1 and 2 status from stored records: `needs` (a pending approval or Manual
prompt names it), `working` (a running call or a live task) or `idle`; what it does now; its tasks in the
latest workflow as segments; the last thing it finished; and `focus`, the ref of the card it works on.

**Work log.** `GET /projects/{pid}/agents/{aid}/worklog?workflow_id=` (`services/worklog.py`) lists one
agent's steps in a workflow (the latest it took part in by default) from stored records only: its
messages (plan, task results, reviews, reads, proposals, report), the tool calls on its tasks (files
written with a preview, writes waiting for approval with the decision, refusals), code committed and
tests run on its branches, its jobs, other approvals, and its live and upcoming tasks. Timed steps come
in order; tasks still to do come last.

**Removing agents.** `DELETE /projects/{pid}/agents/{aid}` archives an agent that has history (messages
by it or in its thread, tasks, approvals, Manual requests, jobs or model calls): `archived_at` is set and
it is disabled, so it leaves the team, the roster and the status list but its records stay readable.
An agent without history is deleted. Removal is refused (409) while the agent works, has a decision or
Manual prompt waiting, holds unfinished tasks in an active workflow, or is the last enabled manager.
`POST .../restore` brings an archived agent back; archived agents are edited only after a restore.
Positions are never reused, so every agent keeps its mark. `config/cli_models.json` lists the models
offered per CLI (exposed as `cli_models` in `/settings`); the human may still type any id that passes the
format check, while Manager proposals (ADR 0010) are held to the list (`agents.model_allowed`).

**Manager self-staffing (ADR 0010, `orchestration/staffing.py`).** The planning prompt tells the
Manager which CLIs and models it may use and how many team slots are free; its plan may carry
`new_agents`. Each proposal is checked in code (see `docs/security.md`). A task assigned to a handle
that is neither an active agent nor an accepted proposal sends the plan back to the Manager once; a
second miss gives the task to the first non-manager agent with a system note and a `task.reassigned`
activity. When proposals pass, the workflow waits in phase `staffing` on a `staffing` approval; the
human approves all, a subset (`selection` in the decision) or none, and the `staffing` phase then
creates the chosen agents (`temporary`, `workflow_id`) and the tasks. Tasks for agents not added go to
the fallback agent, with a note. With `limits.auto_staffing` on, passing proposals are created at once.
When the workflow completes or is cancelled, its temporary agents are archived unless kept
(`POST .../agents/{aid}/keep`, or Restore). A failed workflow can be retried, so its agents stay.

**Canvas.** `services/canvas.py` keeps `canvas.json` (layout only: boards, cards with a `ref`, edges,
and `hidden` refs the human removed). After every transaction that changes workflows, tasks,
approvals, jobs or files, `AppContext.sync_canvas` adds cards for work that has none: each workflow's
goal, its tasks, files agents wrote, its report, approvals and runs, in a free slot near the related
card, joined by an edge; then `canvas.updated` is published. `GET /projects/{pid}/canvas` returns the
layout, its version and what each card's ref shows now (read from the database or the folder, scoped
to the project; unresolved refs are `missing`). `PUT` replaces the layout only with the current
version (409 when stale) and only while the file parses; a hand edit that does not parse is never
overwritten, and readers get the last valid copy from `.coralfish/canvas.last.json`.

## Attached repository (read-only)

A project may attach one local git repository ([ADR 0008](decisions/0008-repository-access-coding-and-experiments.md),
step 1). Nothing is ever written to it, except a project's own folder below `research/<slug>/` when
the project was created inside the repository (ADR 0009).

- **What agents see.** `RepoView` lists files with `git ls-files --cached --others --exclude-standard`,
  so ignored data and run outputs are invisible. `.git/`, `.env*`, key files and other secrets
  patterns are always hidden. Paths follow the same rules as the workspace (no absolute paths, `..`
  or symbolic links), and binary files are not read.
- **Planning.** The manager's plan prompt includes every readable file with its size and the
  README's first 8,000 characters, so tasks can name the files to start from.
- **Read rounds.** A task's reply may contain `reads` (`repo.list`, `repo.read_file`,
  `repo.search`; up to 10 per round). The engine runs them, saves the results and the agent's
  working notes on the task, marks that reply as a `read_request` message and calls the agent
  again. After 8 rounds the agent must answer. Each round is a model call within the workflow's
  call and token budgets. Saved rounds make a restart or a Manual Chat import continue from the
  same round; a redo requested by the human starts with fresh rounds.
- **Keeping prompts small.** CLI calls do not keep a session, so every round resends the prompt.
  - The first call lists every readable file with its size, so the agent can name files at once
    instead of listing folders round by round. Later calls get a folder map.
  - Only the latest two rounds are shown in full (up to 40,000 characters, in `<untrusted>` tags).
    Earlier rounds are reduced to the agent's own notes and the list of what was read; the agent
    can request a file again.
  - Tables and logs (`.csv`, `.json`, `.txt` and similar) are read from the top only (6,000
    bytes), with a hint to search for the rows needed. Other files are read up to 20,000 bytes.

  Replaying the reads of the first real run on the thesis repository (`wf_28363eff097f`, 2026-12-04)
  through this layout gives 24% fewer repository characters over all calls and cuts the largest
  prompt from about 114,000 to 45,000 characters. Fewer rounds from naming files up front is not
  part of that figure.

  Real runs on the same goal and repository, same team (Claude Code manager, Antigravity
  researcher, Codex engineer), 2026-12-04:

  | | Before (`wf_28363eff097f`) | After (`wf_dc4ced725001`) |
  | --- | --- | --- |
  | Finished within the default 400,000-token budget | No (paused, resumed at 800,000) | Yes |
  | Model calls | 17 | 12 |
  | Tokens (in + out) | 517,289 | 271,361 |
  | Read rounds per task (T1, T2, T3) | 4, 3, 3 | 3, 1, 1 |
  | Largest single call (input tokens) | 96,625 | 34,348 |
  | Time from first to last call | 765 s | 244 s |

  With the file list up front, both engineer tasks named ten files in their first round and
  answered after it. Codex still costs about 20,000 input tokens per call of its own overhead.
- **Who may read.** Attaching a repository adds the three read tools to every agent; remove them on
  the Agents page to keep an agent out. Repository tools are refused as `tool_calls`. Which paths a
  task may read is set by the permission ceiling and the task's grants (next section).

## Permission ceiling and task grants

[ADR 0008](decisions/0008-repository-access-coding-and-experiments.md), step 2. `app/permissions.py`.

- **Ceiling (human only).** Per project, each capability is `off`, `ask` or `delegate`, with path
  patterns as scope. Defaults: `repo.read` delegate `**`; `repo.write` ask; `tests.run` delegate;
  `experiment.run` ask; `network` off and locked there. `tests.run` and `experiment.run` take command
  names as scope. `experiment.run` at `ask` is granted at plan time within its names and asked per run
  instead (see "Experiments").
- **Grants (manager, checked by code).** A planned task may carry `permissions` requests. At plan
  time `split_request` decides each one pattern by pattern: the patterns inside a delegated scope
  are granted, and only the rest becomes a `grant` approval while the task waits
  (`waiting_approval`). On an `ask` capability the whole request goes to the human; on `off` or an
  unavailable capability it is refused and logged. Rejecting the excess keeps the granted part. With
  `repo.read` delegated, every task gets the ceiling's read scope by default; a request for
  `repo.read` replaces that default with the requested (narrower or approved) scope.
- **Use time.** `path_checker` decides each read again: a default or manager grant must also lie
  inside the *current* ceiling, so lowering the ceiling applies at once to tasks already planned. A
  grant the human approved may go beyond the ceiling's scope, but nothing passes a capability set to
  `off`. Task prompts list only the files the task may read, and state its permissions.
- **Decisions.** Approving a `grant` approval marks it granted by the human; rejecting refuses it.
  When no grant of a task is pending, the task returns to its earlier status and the workflow runs on.

## Coding tasks

[ADR 0008](decisions/0008-repository-access-coding-and-experiments.md), steps 3 and 5. A task whose grants
include `repo.write` becomes a coding task when the project is in Subscription mode, its agent runs on
Codex CLI or Claude Code and that CLI is enabled; otherwise the prompt says why code cannot change and
the agent describes the change instead. Claude Code runs in the worktree with `--restricted` and file
tools only (`claude_code.coding_args`): it cannot run commands, so its prompt says so and the task's
`tests.run` commands are its only test evidence. The "Code & runs" page lists every branch with its
files, diffstat, test results and full diff, every experiment run, and deletes a finished task's
worktree and `coralfish/` branch at the human's request.

1. **Worktree.** `services/worktree.py` creates a worktree on branch `coralfish/<workflow>-<task>`
   from the repository's `HEAD`, under `data/worktrees/<project>/`, and a private temp folder beside
   it. A resumed task reuses both.
2. **Sandboxed run.** Codex runs with the worktree as its working folder and the `coralfish`
   permission profile (`codex_cli.coding_profile_args`): reads only of the worktree, `:minimal`
   system paths and the interpreter's prefixes from the project's coding settings; writes only in the
   worktree and the temp folder; no network; `approval_policy="never"`. Commands it runs get only
   `PATH`, `HOME`/`TMPDIR` (the temp folder), `PYTHONPATH` (folders in the worktree, for editable
   installs) and `PYTHONDONTWRITEBYTECODE`. The read rounds of section "Attached repository" are not
   used: the agent reads the worktree itself.
3. **Check and commit, outside the sandbox.** `check_and_commit` lists every change with
   `git status`. A change outside the task's `repo.write` grant (checked again against the current
   ceiling), a symbolic link, anything under `.git` or a file over 2 MB is discarded and reported;
   the rest is committed on the task branch as "Coralfish". Git runs without the user's config and
   with hooks disabled, so nothing the agent wrote is executed. A discarded change fails the task;
   allowed changes stay on the branch for inspection.
4. **Review and report.** Peer review receives the diff (up to 20,000 characters). The report gets a
   "Code changes" section written by the platform: branches, files, and the commands to inspect and
   remove them. Merging is always done by the human.
5. **Tests (step 4).** If the task also has a `tests.run` grant (its scope is command names), after the
   commit Coralfish runs each granted command the human named in Settings (at most three) on the
   worktree, through `services/jobs.py`: `sandbox-exec` with no network, reads only of the worktree,
   the interpreter's prefixes and the data folders the human listed, writes only in
   `data/jobs/<project>/<workflow>/<task>-r<revision>-<command>/`, a clean environment, and limits
   (10 min wall clock, CPU time, 4 GB of memory watched across the job's processes, file size, open
   files). The exit code and the end of the log are stored on the task as `code.tests` and given to the
   reviewer as results observed by the platform, next to what the agent says it ran. Failing tests do
   not fail the task; the reviewer judges them. Without the sandbox (Linux) the result is
   `unavailable`.

## Experiments

ADR 0008 step 4, `orchestration/experiments.py`, `services/commands.py`.

1. **Templates.** In Settings the human names experiment commands with typed placeholders and
   optional leading `NAME=value` assignments, plus a time and memory limit per run. A task with an
   `experiment.run` grant sees the commands it may run in its prompt.
2. **Request.** A reply may carry `experiments: [{command, args, reason}]` (up to four). Code checks
   the command against the grant and each value against its type, and stores a `Job` row per run;
   refused requests go back to the agent with the reason. At `ask` one `job` approval lists every
   argv; at `delegate` the runs are queued.
3. **Wait.** The task and its workflow are `waiting_job`. One worker runs queued jobs one at a time
   in a thread, under the job sandbox, on the branch of the coding task the task depends on or on a
   detached worktree at `HEAD` (`data/worktrees/<project>/<workflow>-<task>-run`). Output goes to
   `data/jobs/<project>/<workflow>/<job>/`. The human can cancel any job.
4. **Continue.** When the round's jobs have all ended, the task continues: its prompt shows each
   job's status, exit code, time, memory, the end of its log and small text output files, and asks
   for job ids next to numbers taken from runs. At most three rounds.
5. **Restart.** A job that was running is marked `interrupted` and never restarted; its task
   continues with that result. Queued jobs run.

## What reviewers and the manager see

Every review prompt, the proposal prompt, the report prompt and the prompt of a task whose
dependencies wrote code or ran experiments end with "Observed by Coralfish": platform records, not
agent claims, of each task's branch and commit, the tests Coralfish ran on it (status, exit code,
pytest's summary line) and each experiment run (job id, command, arguments, branch, outcome). The
proposal prompt asks the manager to check any "not run" or "not verified" in a review against them.

A reviewer may also check claims against the code: up to three rounds of `reads` (`repo.read_file`,
`repo.search`, `repo.list`) on the attached repository's HEAD, or with `"task": "T1"` on that coding
task's branch, under the project's default `repo.read` permission and `RepoView`'s rules (secrets
patterns hidden on branches too). Rounds live in memory: a restart repeats that review from its first
round.

## Chat routing

Messages in Chat mode are answered by the agents they @mention (up to three). Without a mention,
the Research Manager answers and may hand off once to a better-placed teammate. Chat is not a
workflow and creates no tasks.

## Modes and the Local Agent Gateway

| Mode | Where each call goes | Cost |
| --- | --- | --- |
| **Subscription** | The agent's CLI (`claude_code`, `codex_cli`, `gemini_cli`) if the gateway enables it; otherwise a Manual Chat prompt | Included in the user's plan; stops before extra usage |
| **Manual Chat** | A prompt waiting in the Manual Chat sheet; the human relays it through the official web app | None |
| **Mock** | The simulated provider | None |
| **Local Model** | Planned (Ollama) | None |
| **Paid API** | The agent's API provider; only with `CORALFISH_ALLOW_PAID_API=true` and consent | Per token |

Gateway pipeline for one call:

1. **Route** (`ProviderRegistry.route`): Subscription mode asks `AgentGateway.usable(cli)`. The answer
   comes from a cached detection (60 s): installed (`--version`), sign-in and billing route
   (`claude auth status`, `codex login status`, the Gemini auth *type*), compliance verdict,
   deployment, probe result, extra-usage state.
2. **Preflight** (`require_usable`): the same checks plus the last known plan state; an exhausted
   window raises `GatewayBlocked("quota")` without starting a process.
3. **Dispatch** (`CLIAdapter.stream`): an argv list, the prompt on stdin, an empty temporary working
   directory, an environment without API keys, a new process group. The session is registered so
   Settings can show running CLIs.
4. **Parse**: JSON Lines from the CLI become `delta`, `thinking` (heartbeat) and `done` events; plan
   state is recorded as it arrives; billing or quota problems raise `GatewayBlocked` immediately.
5. **Timeouts and cancellation**: idle and total timeouts as for any provider. Pause and stop are
   polled every 0.5 s even while a CLI is silent; cancelling the read closes the adapter, which
   sends SIGTERM and then SIGKILL to the process group.
6. **Errors**: crashes and 5xx are retried with backoff (`retry_limit`); `GatewayBlocked` (quota,
   billing, auth, disabled) is never retried: the workflow pauses with the reason and resumes from
   the saved state.

Agents exchange real information: each task's prompt contains the outputs of the tasks it depends
on, the reviewers see the task outputs, and the manager's proposal and report build on the reviews.
With different agents on different CLIs (or Manual Chat), the work moves between vendors.

Nobody reviews their own work. The agent with the `reviewer` role (or the manager, if there is none)
reviews every task it did not write; its own tasks go to the teammate most independent of their
author: one on another vendor's CLI first, then the manager, then team order. Only an agent working
alone reviews its own output, and its prompt says so. Each reviewer gets one call; every review is
tagged with the revision and the task keys it covers, so a phase that re-runs (after a Manual Chat
reply or a restart) does not repeat a finished review, and the proposal sees all reviews of the
current revision.

**Automatic rework.** A reviewer whose verdict is `revise` lists the task keys to redo (its whole
group when it names none) and the issues. Without asking the human, the engine sends those tasks back
to their authors: each gets the reviewer's issues and its previous attempt (up to 12,000 characters),
fresh read rounds, and runs again; a coding task works on its branch, or a fresh copy of the folder in
an in-place project. Then only the redone tasks are reviewed again. `workflows.review_round` counts the
rounds and every review is tagged with its round, so a restart resumes where it was. After
`limits.max_review_rounds` rounds (default 2; 0 turns rework off) the remaining issues go to the
proposal, which must say which are still open, and the human decides as before. The final decision is
never automatic.

**Autopilot (ADR 0012).** With `limits.autopilot_rounds` above 0 (default 0), a completion check runs
after review: the agent most independent of the work judges the outputs and the platform's records
against the goal's `done_when` criteria. When it finds gaps, the engine re-plans by itself with the gaps
as feedback (`workflows.autopilot_round` counts the rounds; they do not use up `max_revisions`). It
hands over to the proposal when the check passes, when a round closed none of the previous gaps, or
when the rounds are used. Gated tool calls and the final decision still wait for the human.
