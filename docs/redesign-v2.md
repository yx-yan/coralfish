# ResearchOS v2 redesign: plan and handoff

- Status: **Done (2026-12-06).** All steps and the rename R1-R3 are complete. The first UI is gone; this file records the decisions and the design.
  See the progress table at the end.
- Date: 2026-12-06
- Owner decisions were made in a design session with Claude Code on 2026-12-06.

This document lets any session or coding agent continue the redesign without the original
conversation. Read it fully before changing the frontend or the project model. When you finish a
step, update the **Progress** table at the end in the same PR.

## 1. Why

The owner's verdict on the current UI: it feels "too AI" and like an admin tool.

- Every page explains itself with a description line. A mode banner and composer hints add more prose.
- Eleven flat navigation items: Dashboard, Chat, Tasks, Approvals, Manual inbox, Agents, Code,
  Files, Memory, Activity and Settings. Things that need the human are split over two pages.
  What happened is split over three.
- A message header can carry five badges.
- The look is the default Tailwind/shadcn zinc + indigo palette.
- Agent state is a small "Working/Idle" word. Progress is a text line.

A first redesign (v1: dark theme, morphing colour blobs, left nav + chat + right panel) was
**rejected**. The owner disliked its layout, the blob avatars and their motion, the colours and
fonts, and found it still admin-like. Do not bring v1 back.

## 2. Decisions made with the owner

1. **Main use:** discuss with agents. When unsure about one agent's work, drill into that agent's
   step-by-step process.
2. **References:** borrow principles, never copy a product's UI. The owner named:
   - Grok Bot: persistent agents in a sidebar, and a three-level status, so you can check on an
     agent without operating it.
   - Muse (now Allume): a nested infinite canvas with mixed cards.
   - Dot: one quiet conversation, almost no chrome.
3. **Skeleton:** agent sidebar + shared research canvas + conversation drawer.
4. **Motion:** "alive" through live agent cursors on the canvas and a subtle working ring on agent
   marks. No morphing blobs or glow washes.
5. **Themes:** light ("warm paper") and dark are both first-class. The user toggles them.
6. **Text:** minimal. No page descriptions, and at most one label per message.
7. **Agents:**
   - Any number of agents per project, each with its own CLI and model, switchable in place.
   - Agents with history are archived, not hard-deleted.
8. **Manager self-staffing:**
   - The Manager may propose new agents in its plan. The backend gates the proposal as an approval,
     approved every time by default; an "auto within limits" setting exists but is off by default.
   - Proposed agents are temporary for the workflow. "Keep" turns one into a permanent member.
   - Guardrails live in code: signed-in CLIs and allowed models only, a team cap (default 6), no extra
     permissions, and the Manager cannot edit or delete existing agents.
   - An unknown handle in a plan must no longer fall back silently. Today `phases.py` gives such a
     task to the first non-manager agent.
9. **Local-first, per project:** each project is a readable local folder the owner can open in
   Finder, VS Code or git. Both placements are supported:
   - its own folder: `~/ResearchOS/<slug>/`;
   - inside an existing repo: `<repo>/research/<slug>/`, with code changes still on worktree branches.
10. **Process:** ADRs first, then small PRs. The app must stay usable after every PR (strangler
    approach: new screens beside old ones until the last PR removes the old pages).

## 3. Prototype

Interactive prototype: <https://claude.ai/artifact/YRSk3RHakPQ9GF3SfiVzdx>. It is private to the
owner, opens on page "v2"; page "v1" is the rejected version.

Copies of the v2 sources are in [`docs/design/v2-prototype/`](design/v2-prototype/):

| File | Screen |
| --- | --- |
| `Home.dc.html` | Projects home + New project sheet |
| `Studio.dc.html` | Project studio: agent sidebar, canvas, conversation drawer |
| `Focus.dc.html` | Agent focus: one agent's work log + thread about it |

The files are a design-canvas format and do not run on their own (they need the canvas runtime's
`support.js`). Read them as a spec:

- the markup is the layout;
- the `renderVals()` script holds the sample data, the light/dark tokens (`t`) and the agent colours
  (`col`).

Sample content (EV aggregators, `sg_ev_aggregator_rl`) is illustrative only.

## 4. Target product structure

### Screens and routes

| Route | Screen | Content |
| --- | --- | --- |
| `/` | **Projects** | One card per project: canvas thumbnail, name, local path (folder or repo icon), agent marks with status, one status phrase ("1 needs you", "Report ready · 2 h"). Dashed "New project" card opens the sheet. |
| `/p/:pid` | **Studio** | Left: agent sidebar. Centre: canvas. Right: conversation drawer. |
| `/p/:pid/a/:aid` | **Agent focus** | Work log of one agent (time, dot, one-line step; click to expand: files read, diff, tests, chart; the step that needs the human is expanded with its decision). Right: thread with that agent. Compact agent rail on the left. |
| sheet | **New project** | Name; "Its own folder" vs "Inside a repo" (repo picker); team preview; live "On your Mac" folder tree preview. |
| sheet | **New / edit agent** | Name, role, runs on (CLI cards with signed-in dot), model chips + free id, colour, "What it does", collapsed Instructions. Edit mode adds Archive. |
| sheet | **Project settings** | Mode, gateway, permission ceiling, repo settings, test/experiment commands, limits, memory. Moved, not redesigned, in the first pass. |

### Studio details

- **Sidebar.** Project name at the top is a switcher back to `/`. Below it, one row per agent:
  - a mark (shape + colour);
  - the name;
  - a few words of the current step.

  `+ New agent` comes last. At the bottom: a mode dot and the theme toggle.
- **Three status levels:**
  1. *Glance* (sidebar row): working = thin rotating arc around the mark; needs you = pulsing dot in
     the agent colour, and the sub-line is coloured; idle/done = nothing.
  2. *Peek* (hover a row): popover with segmented progress, "Step n of m", the current step and the
     previous step.
  3. *Open* (click): the drawer switches to that agent's thread; "Open work →" goes to Agent focus.
- **Canvas:**
  - Agent outputs land as cards: goal, notes, paper stack, nested **board** cards (sub-canvases,
    breadcrumb at top left), code, run (live chart), critic sticky, and the approval card.
  - Edges connect related cards.
  - An approval is a card with a pulsing outline, holding `Run it` / `Ask` / `Not now`.
  - Agent cursors show where each agent is working.
  - Top right: the project path plus "Show in Finder" and "Open in VS Code".
  - Bottom left: zoom.
- **Drawer.** Dot-style:
  - Messages have no bubbles: a small author line (mark + name), then the text, in serif in the light
    theme.
  - Only the human's messages sit on a soft background.
  - Team thread by default; per-agent threads when an agent is selected. Quick-reply chips appear when
    an agent asks a question.
- **"Needs you"** is no longer a page. It is the pulsing sidebar dots, the approval cards on the
  canvas, the project-card phrase on Projects, the tab title and desktop alerts. A filtered list
  (approvals + Manual inbox) can live in a popover from the sidebar if needed.

### Where every current feature goes (nothing may be lost)

| Today | v2 |
| --- | --- |
| Dashboard | Projects card + canvas; usage and plan limits move to Project settings |
| Group Chat (goal / chat modes) | Drawer team thread. The composer gets a "new goal" affordance instead of the mode toggle. |
| Tasks board + task detail | Canvas cards per task output + agent steps in Agent focus; keep a compact task list inside Project settings or as a canvas board for debugging |
| Approvals | Approval cards on the canvas + Agent focus decision step (same backend, `ApprovalCard` logic reused) |
| Manual inbox | Manual prompts appear as "needs you" items with copy/paste UI in the drawer or a sheet |
| Agents | Sidebar + New/Edit agent sheet + in-place CLI/model switch |
| Code & runs | Code and run cards; Agent focus shows diffs, tests and jobs |
| Files | Real folder (Finder / VS Code) + file cards; a read-only file viewer sheet stays for in-app reading |
| Memory | Project settings → Memory (unchanged behaviour) |
| Activity | Agent focus work logs; full log in Project settings |
| Settings, Gateway panel, plan usage, workflow export, pause/resume/retry/stop | Project settings sheet; workflow controls on the goal card and in the drawer header |

## 5. Design system

### Tokens

Implement them as CSS variables switched by `data-theme` on `<html>`. Do not use inline styles as
the prototype does.

| Token | Light (warm paper) | Dark |
| --- | --- | --- |
| bg | `#F3F0E8` | `#0C0C0D` |
| side (sidebar, drawer) | `#ECE8DE` | `#111113` |
| card | `#FFFDF8` | `#18181B` |
| ink | `#1F1C17` | `#F2F1ED` |
| muted (≥4.5:1 on bg and side) | `#6B655A` | `#9C9AA3` |
| line / line2 | `#DDD7CA` / `#C9C1B1` | `#26262B` / `#3A3A41` |
| soft | `#EFEBE2` | `#232327` |
| canvas grid dot | `#D8D1C2` | `#202024` |
| code block | `#F5F2EA` | `#101012` |
| sticky | `#F6ECF7` | `#1F1A24` |
| shadow | `0 1px 2px rgba(60,45,20,.07), 0 10px 28px rgba(60,45,20,.08)` | `0 1px 2px rgba(0,0,0,.5), 0 12px 32px rgba(0,0,0,.35)` |
| cursor label text | `#FFFFFF` | `#0C0C0D` |

### Type

- Light theme: Newsreader (serif) for display, card titles and drawer reading text; Geist for UI.
- Dark theme: Geist for everything.
- Geist Mono for paths and code.
- Self-host the fonts (the app is local-first; do not depend on Google Fonts at runtime).

### Agent identity

An agent is shown as a geometric **mark** (circle, triangle, square, diamond, half-disc) plus a
**colour**, assigned by position. Agents beyond five repeat the shapes with the next colours, and the
user can change the colour.

| # | Shape | Light | Dark |
| --- | --- | --- | --- |
| 1 | circle | `#2D4BD8` | `#7C93FF` |
| 2 | triangle | `#2E7D4F` | `#5FD39A` |
| 3 | half-disc | `#8F6200` | `#F0B94A` |
| 4 | square | `#C23E17` | `#FF7A4D` |
| 5 | diamond | `#8A3FA0` | `#D08BF0` |
| 6+ | cycle shapes | `#1F7A8C` | `#5CC8DB` |

All light colours carry white text at ≥4.5:1; dark colours carry `#0C0C0D` text.

### Motion

| What | How |
| --- | --- |
| Working | 1.4 s linear rotating arc (22/64 dash) around the mark |
| Needs you | 1.8 s scale/opacity pulse dot; approval card outline ring 2.2 s |
| Cards appearing | 0.5–0.6 s fade-up, staggered |
| Run chart | stroke draw as data arrives |
| Agent cursor | **honest**: the cursor moves (CSS transition) to the card the agent is actually working on; idle agents show no cursor. The prototype's random wandering is a placeholder; never animate activity that is not happening ("never fabricate"). |
| Theme switch | 0.4 s background/colour transition |

Respect `prefers-reduced-motion`: no rotation, no pulse, and no cursor travel (jump instead).

### Text rules

- No page or section descriptions. No mode banner. No explanatory placeholder hints beyond a few
  words.
- At most one label per message. Vendor/model, kind and time go in hover/peek.
- Long agent output shows a summary plus "See how"; the full text lives in Agent focus.
- UI text stays in English (AGENTS.md).
- Accessibility: real buttons and links, `aria-label` on icon buttons, visible focus, 44 px touch
  targets, text ≥4.5:1.

## 6. Backend changes

The rules in AGENTS.md still apply: approvals enforced in code, `Workspace.resolve` for every path,
queries scoped by project, a migration for every model change, and no real model calls in tests.

### 6.1 Project folders (ADR 0009)

- **Model.** `Project` gains:
  - `slug`;
  - `placement` (`own` | `repo`);
  - `folder_path` (absolute; for `repo` placement it is `<repo>/research/<slug>`; `repo_path` stays
    the attached repo).
- **Defaults.** `~/ResearchOS` is the default root, configurable in Settings (`RESEARCHOS_PROJECTS_DIR`).
- **Folder layout.** `README.md` (goal and description), `canvas.json`, then `notes/`,
  `literature/`, `data/`, `experiments/`, `reports/`, `documents/`, `decisions/`, `context/`,
  `figures/`.
  - Replace the current `WORKSPACE_DIRS` (`code/` disappears: code lives in the repo/worktrees).
  - `documents/` stays protected: writes need approval.
- **Workspace.** `Workspace` roots at `folder_path`. Keep every check in `Workspace.resolve`
  (no symlinks, no `..`, inside the root).
- **Inside-repo placement amends ADR 0008.** That ADR says the attached repo is never written.
  ADR 0009 must state the exception:
  - writes are allowed only inside `research/<slug>/`, through `Workspace`;
  - code changes still go only through worktrees;
  - `RepoView` stays read-only for everything else.

  The files show up as untracked changes in the owner's repo; that is intended.
- **Migration of existing projects.** Today they live in `data/workspaces/prj_<id>`; jobs live in
  `data/jobs/` and worktrees in `data/worktrees/`.
  - Move each one to `~/ResearchOS/<slug>`. Back up first, as `migrate.py` already does for the DB.
  - Some `prj_*` folders belong to deleted projects. **List them and ask the owner** before deleting
    anything.
- **Reveal endpoint.** `POST /api/projects/{pid}/reveal` with `{"target": "finder" | "vscode"}`.
  - Use argv lists only: `open -R <path>` and `open -a "Visual Studio Code" <path>`.
  - The server stays bound to loopback. The path comes from the DB, never from the request.

### 6.2 Canvas (ADR 0009)

- **File.** `canvas.json` in the project folder holds **layout only**: boards, card positions and
  sizes, edges, and which card is in which board.
  - Schema v1: `{"v": 1, "boards": {"root": {...}, "<id>": {...}}, "cards": {"<id>": {"board", "kind",
    "x", "y", "w", "h", "ref", "author"}}, "edges": [{"from", "to", "style"}]}`.
  - `kind` is one of: `goal`, `note`, `file`, `paper`, `code`, `run`, `approval`, `board`, `sticky`,
    `task`.
  - `ref` points at a DB row (task, approval, job, message) or a project-relative file path.
- **Source of truth.**
  - The DB stays the source of truth for workflow state (AGENTS.md); a card only references it.
  - The file is the source of truth for layout, so the owner can read and version it.
  - Unknown refs render as "missing".
- **Auto-placement.** When a step produces output (note written, code committed, job started,
  approval created), the backend adds a card near its parent card, a free-slot search on a grid.
- **Writes.** Card moves by the human use `PUT /api/projects/{pid}/canvas` with an etag/version.
  Agents never edit layout directly.
- **Events.** Emit `canvas.updated`.

### 6.3 Agent status and steps

- **Level 1 status:** `idle | working | needs_you | done | error | archived`. Derive it from:
  - the running call (`Agent.status`);
  - pending approvals, Manual requests and plan questions for the agent's tasks;
  - the latest task state.
- **Level 2 / 3 steps.**
  - `GET /api/projects/{pid}/agents/{aid}/steps` returns ordered steps
    `{id, at, kind: read|search|write|run|test|ask|plan|review, title, meta, status: done|live|needs|todo, detail_ref}`.
  - Build them first from existing records: activity, tool calls, tasks, jobs, approvals.
  - Add a table only if that proves too lossy (then add a migration).
  - The Agent focus "expand" loads `detail_ref`: diff, file list, test results or run metrics.
- **Cursor target.** `current_card_id` per working agent, from the step's ref → card.

### 6.4 Agents

- `DELETE /agents/{aid}` archives (`archived_at`) when the agent has messages or tasks; otherwise it
  deletes. Archived agents are hidden from the sidebar and the roster, but kept for history.
- Model allowlist per CLI in `config/cli_models.json` (aliases such as `opus`, `sonnet`, `haiku`;
  free ids still pass the existing regex). Expose it through `/settings`.
- An agent whose CLI is not enabled or signed in shows a grey dot and cannot be selected for new work.

### 6.5 Threads

`Message.thread`: `"team"` or an agent id (migration; existing messages become `team`). A per-agent
thread is a direct conversation with that agent (today's `@mention` routing in `chat.py`).

### 6.6 Manager self-staffing (ADR 0010)

- **Plan schema.** `prompts.Plan` gains `new_agents: [{name, role, cli, model, reason}]`. The
  roster sent to the Manager lists the enabled CLIs, the allowed models and the remaining team
  slots.
- **Gate.** A plan with `new_agents` creates an approval of kind `staffing` and pauses the workflow
  (same mechanics as other approvals).
  - The human can approve a subset (checkboxes on the card).
  - On approval, create the agents, then the tasks.
- **Model.** `Agent.temporary` (bool), `Agent.workflow_id`, `Agent.kept_at`. When the workflow ends,
  temporary agents not kept are archived.
- **Checks in code:**
  - CLI enabled + signed in;
  - model allowed;
  - team size ≤ `limits.team_max` (default 6);
  - new agents get default tools only;
  - the Manager cannot change or archive agents.
- **Unknown handles.** A task assigned to an unknown handle is rejected. Re-ask the Manager once;
  then assign to the fallback and post a visible system note. Never fall back silently.
- **Setting.** `limits.auto_staffing` (default `false`). When true, proposals within limits are
  created without an approval, and the human is told.
- **Tests.** Add them to `test_security.py`: no approval → no agent; disabled CLI refused; over the
  cap refused; the Manager cannot edit others.

## 7. Frontend architecture

- **Stack (unchanged).** React 19, react-router 8, TanStack Query 5, Tailwind 4, Vite, Vitest,
  Playwright. No canvas library: pan/zoom with CSS transforms on one layer, edges in an SVG layer,
  cards as DOM.
- **Structure.** Strangler: old `pages/` keep working until PR 10.

  ```
  src/app/        router, shells (ProjectsShell, StudioShell), theme provider
  src/theme/      tokens.css (CSS variables per data-theme), fonts
  src/ui/         primitives: AgentMark, StatusRing, NeedsDot, Card, Button, Sheet, Popover, Chip
  src/features/
    projects/     Projects home, NewProjectSheet
    studio/       Sidebar (rows, peek), Drawer (threads, composer)
    canvas/       Canvas, layers, card renderers per kind, cursors, zoom, boards/breadcrumb
    agents/       AgentFocus (work log, step details), AgentSheet, ModelSwitcher
    needs-you/    ApprovalCard (reused logic), ManualPrompt, StaffingCard
    settings/     ProjectSettingsSheet (moved Settings, Gateway, Permissions, Memory, Activity)
  src/lib/        api, queries, events (SSE), types (extend, do not fork)
  ```
- **SSE.** Handle the new events `canvas.updated` and `agent.updated` (now with status) and refetch.
  The DB stays authoritative.
- **Tests.**
  - Keep `scripts/check.sh` green on every PR.
  - Rewrite the Playwright specs (`demo`, `manual`, `mobile`, `permissions`, `repo`) for the new
    screens before deleting old pages, keeping the same coverage.
  - Regenerate `docs/screenshots` from real runs (`SCREENSHOTS=1`).
- **Mobile.**
  - The sidebar collapses into a top strip of agent marks.
  - The canvas becomes a vertical card list (same cards, no pan).
  - The drawer becomes a bottom sheet.

## 8. Implementation plan

One PR per row; each must leave the app usable and `scripts/check.sh` green.

| # | PR | Done when |
| --- | --- | --- |
| 0 | This document + prototype copies + AGENTS.md pointer | merged |
| 1 | ADR 0009 (local project folders + canvas file) and ADR 0010 (Manager self-staffing) | ADRs accepted by the owner |
| 2 | Backend: project folders, both placements, migration of existing workspaces (with owner-confirmed cleanup), reveal endpoint | tests for both placements, the migration and path confinement; existing tests pass |
| 3 | Frontend foundation: tokens, fonts, theme toggle, `src/ui` primitives, new router shells; old pages still reachable | light/dark render; unit tests for primitives |
| 4 | Projects home + New project sheet | e2e: create a project in each placement; it opens in Studio |
| 5 | Studio shell: agent sidebar with 3 status levels (+ status/steps endpoint), drawer with team and per-agent threads (`Message.thread` migration) | e2e: chat with the team and with one agent; status levels follow a mock workflow |
| 6 | Canvas: `canvas.json` API, auto-placement, card kinds, boards, approval card, honest cursors, zoom | e2e: the demo workflow produces cards; approving on the canvas resumes the workflow |
| 7 | Agent focus view | e2e: open an agent, expand steps, decide an approval from the log |
| 8 | Agent management: archive/delete, model allowlist, Agent sheet, in-place CLI/model switch | tests for archive and allowlist; e2e: add an agent, switch its model |
| 9 | Manager self-staffing per ADR 0010 | security tests listed in 6.6; e2e: approve one of two proposed agents; Keep |
| 10 | Remove old pages and routes, Project settings sheet complete, e2e parity, screenshots, docs (`architecture.md`, README, roadmap). Split with the owner (2026-12-06) into 10a settings sheet + workflow controls, 10b the rest of the old pages, 10c mobile + e2e rewrite, 10d removal | no old page left; every feature in the section 4 table reachable |

## 9. Open questions (ask the owner when you reach them)

- Inside-repo placement: should `research/<slug>/` be added to the repo's `.gitignore` by default, or
  committed? (Proposal: committed; the owner decides per project.)
- Memory: decided 2026-12-06: it stays in Project settings (a Memory tab); a canvas board may come later.
- The old "Goal vs Chat" composer toggle: replace it with a "/goal" command or a button on the goal
  card?
- Default projects root: decided with the rename, `~/Coralfish` for new installs (section 11).

## 10. How to resume in a new session

1. Read `AGENTS.md`, then this file, then the ADRs it names.
2. `git log --oneline -20` and `gh pr list` to see which steps landed; compare with **Progress** below.
3. Skim `docs/design/v2-prototype/*.dc.html` for the screen you are building.
4. Continue with the first unchecked row (the rename rows R1-R3 come before step 8). Keep PRs small. Ask the owner the open question attached
   to a step before coding it.
5. Update **Progress** in the same PR.

## 11. Rename to Coralfish (owner decision, 2026-12-06)

The owner found "ResearchOS" too narrow: the product is a team of AI agents that works on any
project in a local folder, not only research. Steps 8-10 wait until the rename is done.

### Decision

- **Name: Coralfish.** Project number 010 stays. It joins the owner's fish-named tools (Archerfish,
  Earfish, Lanternfish, Flyingfish, Focusfish).
- **Story:** a coral reef is built by many small polyps, a little at a time. The agents are the polyps;
  the project folder and its canvas are the reef, growing on the owner's own Mac, always in view.
- **Logo:** `assets/logo.svg` (source of truth) and `assets/logo.png` (1024 px), both committed
  with this plan. On the brand navy tile `#14213D` (824 × 824 in a `100 100 824 824` viewBox,
  corner radius 185):
  - the white 盐鱼鲜 brand fish swims at the top left;
  - a cream `#F4F1EA` coral grows from the bottom edge;
  - the coral's branch tips are the agents' shapes from the UI: amber circle `#FFB020`, orange square
    `#FF7A4D`, blue triangle `#7C93FF`, purple diamond `#D08BF0`.

  The gill and eye cut-outs are painted in navy, not masked (macOS renders SVG masks jaggedly).
  Rejected alternatives: Pilotfish (fish escorting a bigger fish) and Gobyfish (a goby keeping watch
  over a burrow).
- **Name check (2026-12-06):** no notable project uses the name. The GitHub repositories called
  "coralfish" have at most one star and are unrelated.

### What changes and what stays

Everything a person sees takes the new name. Identifiers that existing data, folders or repositories
depend on keep working through a fallback, so nothing the owner already has breaks.

| Area | Today | After | Compatibility |
| --- | --- | --- | --- |
| Product name in UI, README, docs, AGENTS.md, CLAUDE.md, prompts | YanX ResearchOS, ResearchOS | Coralfish | none needed |
| Accepted ADRs (0001-0010) and `docs/releases/v0.1.0.md` | ResearchOS | unchanged (history) | add one line to ADR 0009: "Renamed to Coralfish; see redesign-v2.md section 11" |
| Environment variables | `RESEARCHOS_*` (23 names, see `.env.example`, `config.py`) | `CORALFISH_*` | `RESEARCHOS_*` still read when the new name is unset (pydantic `AliasChoices`, new name first); log one warning that lists the old names in use |
| Default projects root | `~/ResearchOS` | `~/Coralfish` | existing projects store absolute `folder_path`: nothing moves |
| Database file | `data/researchos.db` (+ `-wal`, `-shm`) | `data/coralfish.db` | at startup, if only the old file exists, rename it (with `-wal`/`-shm`) before opening; backups keep using the database's stem |
| Project folder marker | `.researchos/project.json`, `.researchos/canvas.last.json` | `.coralfish/…` | read both; `RESERVED_NAMES` holds both; a folder with only `.researchos/` is renamed to `.coralfish/` on first use (`os.rename`, logged) |
| Coding branches | `researchos/<wf>-<task>` | `coralfish/<wf>-<task>` | `worktree.remove` accepts both prefixes; existing branches keep their names |
| Git identity of agent commits | `ResearchOS <researchos@localhost>` | `Coralfish <coralfish@localhost>` | none (only new commits) |
| Codex permission profile (`codex_cli.PROFILE`) | `researchos` | `coralfish` | none: passed inline with `-c`, not in the owner's Codex config (checked) |
| Manual Chat prompt header | `[ResearchOS manual request …]` | `[Coralfish manual request …]` | none: importing a reply does not parse the header (checked) |
| Workflow export file | `researchos-<wf>-r<n>.md` | `coralfish-<wf>-r<n>.md` | none |
| Logger names, temp-dir prefixes | `researchos.*`, `researchos-*` | `coralfish.*`, `coralfish-*` | none |
| Browser storage | `researchos.notify`, notification tag `researchos-attention` | `coralfish.*` | read the old key once and move it |
| Packages | `research-os` (`backend/pyproject.toml`), `research-os-frontend` (`frontend/package.json`) | `coralfish`, `coralfish-frontend` | refresh `package-lock.json` with `npm install` |
| macOS app | `ResearchOS.app`, bundle id `com.yx-yan.researchos`, Info keys `ResearchOSRoot`/`ResearchOSPort`, `RESEARCHOS_APP_ROOT`, logs `~/Library/Logs/ResearchOS/` | `Coralfish.app`, `com.yx-yan.coralfish`, `CoralfishRoot`/`CoralfishPort`, `CORALFISH_APP_ROOT`, `~/Library/Logs/Coralfish/` | a new app; tell the owner to move the old `ResearchOS.app` to the Trash |
| App icon and favicon | `frontend/public/favicon.svg` (old mark), no AppIcon | `assets/logo.svg` as favicon; `desktop/macos` builds `AppIcon.icns` from it (other repos use `macos/make_icon.swift`; rebuild that approach) | none |
| Docker | image `research-os:local`, volumes `researchos-data`, `researchos-projects` | image `coralfish:local` | keep the volume names (renaming them loses data); add a comment |
| v2 brand mark (`src/ui/BrandMark.tsx`) | four agent pieces | open question for the owner: keep it, or use the coral logo at small size | — |

### Steps

| # | Step | Done when |
| --- | --- | --- |
| R1 | One PR in this repository, before the GitHub rename: every row of the table above, with tests for each fallback (old env vars, database rename, marker read and rename, both branch prefixes, storage key move). Update README (logo at the top), `docs/architecture.md`, `docs/security.md`, `docs/provider-compatibility.md`, `docs/roadmap.md`, AGENTS.md, CLAUDE.md, `.env.example`, Dockerfile, docker-compose, `scripts/*.sh`, `frontend/playwright.config.ts`, `backend/tests/conftest.py`, `desktop/macos/*`. Regenerate `docs/screenshots` only if the visible name changed in them. | `scripts/check.sh --e2e` green; `git grep -i researchos` only finds the fallbacks (each with a comment), ADR history, the v0.1.0 release notes, migration code and the fallback tests |
| R2 | With the owner: `gh repo rename coralfish` (GitHub redirects the old URLs); set the description and topics; add a social preview (1280 × 640, built from the logo); `git remote set-url origin` to the new URL; stop any running server or app; rename `~/Documents/GitHub/research-os` to `~/Documents/GitHub/coralfish`; run `scripts/setup.sh` again (the `.venv` holds absolute paths); `make -C desktop/macos install` for the new app. The owner's project folders stay where they are. Moving `~/ResearchOS` to `~/Coralfish` is optional; if they move it, relink each project (`POST /projects/{pid}/folder/relink`). | the app starts from the new folder and the owner's projects open |
| R3 | Other places: `~/Documents/GitHub/PROJECTS.md` row 010; `~/Documents/GitHub/CLAUDE.md` table row; yanx-website `src/lib/content/seed-data.ts`, `supabase/projects.sql`, `supabase/seed.sql` and the production row for project 010 (name, repository link, logo), through that site's usual PR flow; the coding agent's own memory notes, if it keeps any | every reference to project 010 says Coralfish and links to `yx-yan/coralfish` |

## Progress

| # | Status | PR | Notes |
| --- | --- | --- | --- |
| 0 | done | #30 | handoff doc |
| 1 | done | #31 | ADR 0009, ADR 0010 accepted 2026-12-06 |
| 2 | done | #32 | project folders, both placements, legacy copy/cleanup, reveal; frontend still uses the old Settings form |
| 3 | done | #33 | tokens + self-hosted fonts (Geist, Geist Mono, Newsreader), `src/ui` primitives, `/next` routes (Projects list, Studio frame with the real agent sidebar, `/next/kit`), "v2 preview" link in the old sidebar. New screens stay under `/next` until step 10 moves them to `/`. |
| 4 | done | #34 | Projects home (canvas thumbnail, folder, agent marks, status phrase, summary) and New project sheet (both placements, live folder preview from the backend, folder name); `GET /projects/overview`, `GET /projects/folder-preview` |
| 5 | done | #35 | sidebar with three status levels (`GET /agents/status`: needs / working / idle, now, task segments, last), drawer with the team thread and a direct thread per agent (`Message.thread`, migration 0004), Goal chip in the team composer. Approvals still open in the classic view until the canvas (step 6). |
| 6 | done | #36 | `services/canvas.py` (validate, versioned replace, last-good copy, auto-placement after relevant transactions, ref views), `GET/PUT /canvas`, agent `focus`; frontend canvas: pan/zoom/fit, edges, card bodies (goal, task, file, approval with Approve/Ask/Reject, run, board), drag, keyboard nudge, remove (hidden), boards with breadcrumb and drop-to-move, honest cursors, "N waiting" jumps to the card |
| 7 | done | #37 | `/next/p/:pid/a/:aid`: agent rail, header with progress, work log from `GET /agents/{aid}/worklog` (expand: Markdown, files read, file preview, diff, tests, job log; waiting step expanded with Approve/Reject), workflow picker, thread on the right; "Open work →" from the studio drawer |
| R1 | done | #39 | rename in the repository (section 11): env vars, DB rename, `.coralfish/` marker, `coralfish/` branches, `coralfish.notify` storage key, `Coralfish.app` + `AppIcon.icns`, favicon, packages, docs and fallback tests |
| R2 | done | | GitHub renamed to `yx-yan/coralfish` (description + topics updated), remote and local folder renamed to `coralfish`, `setup.sh` re-run, `Coralfish.app` installed, real DB auto-renamed to `data/coralfish.db` with all 6 projects intact |
| R3 | done | yanx-website#29 | `PROJECTS.md`, `CLAUDE.md`, and `yanx-website` PR #29 for project 010 |
| 8 | done | #40 | `DELETE /agents/{aid}` archives an agent with history (else deletes), refused while it works, waits for the human, holds unfinished tasks or is the last manager; `POST .../restore`; `archived_at` (migration 0005); positions never reused. `config/cli_models.json` allowlist (from `claude --help`, `codex debug models`, `agy models`, 2026-12-06) in `/settings`, `model_allowed()` for step 9. Agent sheet (name, role, runs on with ready dots, model chips + free id, colour stored as `tone-N`, what it does, Instructions with handle and system prompt, Archive, Restore under New agent); `ModelSwitcher` in the drawer header and Agent focus; "+ New agent" and an edit button per sidebar row; a grey dot when the CLI cannot run in Subscription mode (the engine still falls back to Manual Chat, as before). Tools and paid-API settings stay in the classic Agents page until step 10. |
| 9 | done | #41 | `orchestration/staffing.py`: staffing offer in the planning prompt (CLIs usable now, allowlisted models, free slots), `Plan.new_agents` checked in code (engine per mode, model allowlist, `team_max` default 6 and 3 per plan, new handle, no manager role, no extra fields), unknown handles asked again once then re-assigned with a note, `staffing` approval + phase with subset `selection`, checks repeated on approval, temporary agents (`temporary`, `workflow_id`, `kept_at`, migration 0006) archived when the workflow completes or is cancelled (not on failure: it can be retried), Keep / Restore make them permanent, `limits.auto_staffing` (off). Mock proposes two agents when the goal asks for new agents. Frontend: staffing card on the canvas with checkboxes ("Add N", Ask, Not now), Keep in the Agent sheet, "temporary" in the sidebar, team size and automatic staffing in the classic Settings limits. Canvas fix: a human edit refused as stale (409, the backend placed cards meanwhile) is replayed once onto the newest canvas (`rebase` in `geometry.ts`) instead of being dropped. |
| 10a | done | #42 | Project settings sheet (sidebar button): General (name, mode, paid providers, security), Engines (Agent Gateway), Permissions, Repository (+ coding and experiment settings), Limits, Usage & workflows (numbers, plan limits, workflows with export, reports), Memory, Activity; the classic panels reused as they are. `WorkflowControls` (Pause, Resume, Retry, Stop with a confirm, Export) on the goal card and in a strip under the drawer header. |
| 10b-1 | done | #43 | 10b split in two. Manual Chat: "N prompts to relay by hand" strip in the drawer (all in the team thread, one agent's in its thread) opens a Manual Chat sheet with the classic copy/paste cards. Project settings → Tasks: compact list grouped by status, a row opens the task detail in place. Files sheet (sidebar folder button, and "Open" on a file card at that file): workspace tree, preview, upload, download, delete, and the read-only repository; its selection lives in local state (`useViewParams`), so the studio URL stays put. |
| 10b-2 | done | #44 | Code & runs sheet (sidebar row, and "Open" on a run card): branches with diff and delete, every test and experiment run (the classic panel, `CodePage embedded`). Agent sheet: Effort chips (Default, Low, High, Max; CLIs use it too), a Tools fold (checkboxes, gated tools marked "asks you first"), a Paid API fold (provider, API model, max output tokens; sent only when changed). Agents turned off in the classic page are listed under New agent with Turn on, since the studio hides them. |
| 10c | done | #45 | Below `lg` (`useWide`): `MobileStrip` (back, project, Files, Code & runs, settings, theme; agent marks with status open their thread), `CardList` (the same cards in reading order, boards, "N waiting" scrolls to the card), the drawer as a bottom sheet (`Sheet placement="bottom"`) from a "Message the team" bar. Parity found while rewriting the specs: the approval card title opens an Approval sheet with the classic `ApprovalCard` (proposed action, risk, cost, file content, decision note, Request changes), also "Details" on the Agent focus decision step; the tab title counts what waits (`useProjectAttention`). Sheet fix: Escape and Tab are handled on the document for the top sheet, so Escape still closes a sheet after the focused button disappears. Specs demo, manual, mobile, permissions, repo now run on `/next`. Left for 10d: a v2 toggle for desktop alerts (the preference is honoured, but only the classic sidebar can change it). |
| 10d | done | #46 | Classic pages, `Layout` and chat components deleted; the v2 screens moved from `/next` to `/` (`/next/...` and `/p/:pid/<page>` redirect; a classic file link opens the Files sheet). Sheet bodies moved to `app/panels/` without their page headers. The Files sheet is in the URL (`?file=`), so links from Usage, the work log and old bookmarks open it. Parity found on removal: "Use the demo goal" (Mock mode) and up to five workspace file references in the drawer composer, Project context in the New project sheet, a Desktop alerts switch in Project settings → General. Fix: the file tree is sorted depth-first (the API lists a folder's subfolders before its files, so nested files showed under the wrong folder). Screenshots regenerated from a real run (`SCREENSHOTS=1`); README, architecture, roadmap, AGENTS.md updated. |
