# Roadmap and development plan

"Planned" means not implemented. Since 2026-12-04 the project is **subscription-first**
([ADR 0007](decisions/0007-subscription-first-cli-gateway.md)): the MVP must run end to end with no
paid API key.

## Subscription-first plan

Priority order: prove CLI calls, message passing, task assignment, approval and resume first; polish
the UI afterwards.

| Step | Status |
| --- | --- |
| 1. Check local CLIs (install, version, login, flags) and vendor terms with real minimal tests | **Done** 2026-12-04: Claude Code verified; Codex and Gemini CLIs not installed at the time (Codex probe passed later, step 9; Gemini moved to Antigravity CLI, step 12); terms in `provider-compatibility.md` |
| 2. Local Agent Gateway: detection, auth status, async subprocesses, prompt dispatch, stream parsing, structured responses, sessions, timeouts and cancellation, rate limits, permissions, error recovery | **Done** (`backend/app/gateway/`, `tests/test_gateway.py`) |
| 3. Adapters: ClaudeCodeAdapter, CodexCLIAdapter, GeminiCLIAdapter | **Done**; Claude verified live, Codex unverified (not installed), Gemini disabled by policy |
| 4. Modes: Subscription, Manual Chat, Mock; Paid API opt-in only | **Done** |
| 5. Zero additional billing: no API fallback, API-key logins refused, extra usage stops, plan limits pause and resume, Unknown shown as Unknown | **Done** |
| 6. Compliance table; adapters enabled only when allowed; Manual Chat fallback | **Done** |
| 7. End-to-end MVP without a paid key: real multi-agent workflow on `claude -p` | **Done**: `scripts/verify_subscription.py --workflow` passed |
| 8. Minimal UI: mode picker, Agent Gateway panel (status, probe, plan usage, consent), Manual inbox, per-agent CLI | **Done** |
| 9. Verify Codex CLI live (`npm i -g @openai/codex`, `codex login`, probe, workflow with the engineer on Codex) | **Done** 2026-12-04 (0.174.0): probe, and the full workflow with every agent on Codex (7 calls, 149 s) |
| 10. Cross-vendor workflow: manager on Claude Code, engineer on Codex, researcher on Gemini via Antigravity CLI | **Done** 2026-12-04: `verify_subscription.py --workflow --cli team`, 8 calls across three vendors, 0 failures, 150 s |
| 11. Local Model Mode with Ollama | Planned |
| 12. Gemini subscription without copy-paste | **Done** 2026-12-04: Antigravity CLI adapter (terms allow subagent use); Gemini CLI stays disabled |
| 13. UI polish: plan-usage meters on the dashboard, per-message vendor badges, inbox notifications | **Done** 2026-12-05: dashboard meters per window from what each CLI reports (Unknown when it reports nothing), extra-usage state; each message records the CLI and model that actually answered it and shows a vendor badge; pending approvals and manual prompts in the tab title and as opt-in desktop alerts |

## Repository access, coding and experiments

[ADR 0008](decisions/0008-repository-access-coding-and-experiments.md) (accepted, implemented): agents read an
attached repository, write code in an isolated worktree and run allowlisted tests and experiments,
under a permission ceiling set by the human; the manager may only grant permissions inside it.

| Step | Status |
| --- | --- |
| 1. Attach a repository read-only: `RepoView`, `repo.*` read tools, bounded read loop, attach and browse UI | **Done** 2026-12-04: tests, E2E, and real runs on a thesis repository (12 calls, 271k tokens after the read-efficiency changes) |
| 2. Permission ceiling and task grants: data model, Settings UI, validation at plan time, approvals for `ask` grants | **Done** (tests and E2E) |
| 3. Worktrees and coding tasks on Codex, with the post-run diff check, after a real test of its sandbox flags | **Done** (sandbox tested for real; engine with a stand-in Codex in tests); first real coding run on a thesis repository 2026-12-04 (Codex wrote 3 passing tests on its branch, ~126k tokens) |
| 4. Job runner for `tests.run` and `experiment.run`, after a real test of the macOS sandbox and limits | **Done** 2026-12-05: sandbox and limits tested for real; `tests.run` runs named test commands on a coding task's branch and the reviewer sees the observed result; `experiment.run` runs typed command templates as background jobs in the database (approval per run at `ask`, cancel, `interrupted` after a restart). Real run: a short PPO training of the thesis repository in the sandbox (14 s, 1.8 GB). Full workflow verified 2026-12-05 (see step 5) |
| 5. Claude Code as a second coding CLI; UI for diffs, branches and jobs | **Done** 2026-12-05: `--restricted` file-tools-only mode tested for real (7 runs: all reads, writes and searches outside the worktree refused, no Bash or web tools); tests with a stand-in CLI; "Code & runs" page with branches, diffs, test results, branch removal and every run. **Full workflow verified** 2026-12-05 on the thesis repository (`wf_bf1196564408`): Claude Code wrote `build_summary` and two tests on its branch, Coralfish ran the suite in the sandbox (92 passed), a second task ran two PPO smoke trainings (seeds 0 and 1, about 15 s each) and reported numbers that match their `summary.json`; 8 calls, 82k tokens, 98 s active |

## Done in v0.1 (before the subscription-first change)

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

## Done after v0.1

- Parallel execution of independent tasks (2026-12-05): tasks whose dependencies are done run at the
  same time on different agents, up to `max_parallel_tasks`; a task waiting for a human or for its
  runs no longer holds back the others; calls in flight count against the call limit. Verified live
  with the three-vendor team: T1 on Antigravity and T2 on Codex overlapped for 15.8 s.
- Alembic migrations (2026-12-05): `app/migrations`, run at startup. Databases from before are
  adopted (brought to the baseline the old way, then stamped), a backup is made before any migration
  of an existing database, and migrations run with foreign keys off so rebuilding a table cannot
  cascade-delete its children. Checked on a copy of a real database (635 rows unchanged, no
  difference from the models).
- Redesign v2 (2026-12-06, [redesign-v2.md](redesign-v2.md)): projects in real folders (ADR 0009), a
  studio per project (agent sidebar with three status levels, a canvas of cards saved in
  `canvas.json`, a conversation drawer with a thread per agent), Agent focus with each agent's work
  log, agent management (archive, model allowlist, in-place model switch), Manager self-staffing
  (ADR 0010), Project settings in one sheet, and a phone layout. The first UI's pages were removed;
  their panels live on in the sheets and old addresses redirect.
- First-run guide (2026-12-06): **Get started** on the Projects page shows each subscription CLI's
  next step (install, sign in with the exact command, API-key login refused, verify) from the Agent
  Gateway's own status, opens Engines without a project, and points to the Mock demo; it can be hidden.
  New projects choose **Runs on** (Your subscriptions when a CLI is ready, else Mock); a Subscription
  project moves default agents off CLIs that are not set up here. E2E runs now pin every CLI path to a
  missing binary, so results no longer depend on what the machine has installed.
- PDF text (2026-12-06): a PDF in the project folder reads as its text layer with `--- page N ---`
  markers (pdfminer.six, which restores word spaces in LaTeX output; at most 300 pages and 2M
  characters, cached per file version), for agent file reads, referenced files, the Files preview and
  card previews. Scanned PDFs return a note instead of empty text; no OCR.
- Workflow export (2026-12-05): one Markdown file per workflow, built from stored records only
  (plan, task outputs with verification status, code and tests, experiment runs, reviews, decision,
  report, every model call, timeline, diffs), with machine paths hidden; download or save to Files.

## Planned

- Multi-turn tool calling beyond repository reads (read rounds exist for an attached repository; ADR 0008).
- Per-agent spending caps and per-provider rate limiting.
- Semantic memory search (embeddings, `sqlite-vec`), memory summarisation.
- Authentication and multi-user access control before any non-local deployment.
- Ollama preset and a local-model setup guide (Local Model Mode).
- Paid API adapters (optional extension): verify OpenAI, Anthropic and Gemini APIs live only if
  someone wants that mode; DeepSeek was verified 2026-12-04.
- Parallel jobs (experiments run one at a time) and GPU memory limits.
- User-defined workflow templates (possibly on LangGraph, see ADR 0001).
- Export a workflow as PDF (Markdown export exists).

## Under policy review

- Gemini CLI under the user's own Google login: disabled until Google documents that a personal app
  may start it (Google One plans moved to Antigravity CLI, which is enabled; see step 12). See
  `docs/provider-compatibility.md`.
