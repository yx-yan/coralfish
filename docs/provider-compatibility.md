# Provider compatibility (subscription-first)

How each vendor can be used **without buying API credit**, what its own documentation says about
that use, and what was actually tested on a real machine. Last checked **2026-12-04**. Re-check the
sources before relying on this table: vendor terms and CLI flags change often.

Scope: ResearchOS runs on the user's own machine, for that user only, bound to `127.0.0.1`
(*personal local use*). It starts each vendor's **unmodified official CLI** as a subprocess under the
login the user created with that CLI. ResearchOS never reads, stores or forwards OAuth tokens,
cookies or other credentials, and does not offer the subscription to anyone else. A team server, a
hosted product or a public API built on these subscriptions (*shared use*) is not allowed and
disables every subscription adapter (`RESEARCHOS_DEPLOYMENT=shared` or a non-loopback host).

## Summary

| Vendor | Access method | Subscription use | Personal local | Shared | Tested on this machine | Adapter |
| --- | --- | --- | --- | --- | --- | --- |
| Anthropic | Claude Code CLI `claude -p --output-format stream-json` | Claude Pro/Max/Team login (`claude.ai`) | **allowed** | not allowed | **Pass** (2.1.335, 2026-12-04): probe + full workflow | **Enabled** after the probe |
| OpenAI | Codex CLI `codex exec --json` | ChatGPT plan login (`codex login`) | **allowed** | not allowed | **Pass** (0.174.0, 2026-12-04): raw call, probe, full workflow | **Enabled** after the probe and the user's extra-credit confirmation |
| Google | **Antigravity CLI** `agy --input-format stream-json --output-format stream-json` | Google account (AI Pro/Ultra via Google One, or free) | **allowed** (as a subagent) | not allowed | **Pass** (1.5.24, 2026-12-04): raw calls, tool-denial test, probe, workflow tasks | **Enabled** after the probe |
| Google | Gemini CLI `gemini --output-format stream-json` | No longer serves Google One plans (since 2026-06-18) | **unconfirmed** | not allowed | Not installed; not tested | Implemented, **disabled by policy**; replaced by the Antigravity adapter |
| Any | Official web apps (ChatGPT, Claude, Gemini) | Any plan | allowed (the human copies and pastes) | n/a | Covered by tests (`test_gateway.py`, `e2e/manual.spec.ts`) | **Manual Chat mode** |
| Any | Paid API keys | Not a subscription | Optional extension, off by default (`RESEARCHOS_ALLOW_PAID_API`) | n/a | DeepSeek verified 2026-12-04 (`docs/providers.md`) | Paid API mode |

The verdicts live in code (`backend/app/gateway/compliance.py`), so enabling an adapter for a new use
is a reviewed change with a source, not a runtime switch.

## Anthropic: Claude Code CLI

**What the vendor documents** ([Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance),
[Headless mode](https://code.claude.com/docs/en/headless)):

- "OAuth authentication is intended exclusively for purchasers of Claude Free, Pro, Max, Ultra, Team,
  and Enterprise subscription plans and is designed to support ordinary use of Claude Code and other
  native Anthropic applications."
- Developers "may not" route requests "through Free, Pro, Max, or Ultra plan credentials on behalf of
  their users", and "may not collect, store, or intermediate Claude.ai credentials or session tokens."
- The policy does not prevent "an end user from signing in to the unmodified Claude Code binary with
  their own Claude subscription."
- "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude
  Code and the Agent SDK."
- `--bare` skips the subscription login and needs `ANTHROPIC_API_KEY` (per-token billing). ResearchOS
  never uses `--bare`.

**Verdict.** Personal local use: allowed (the user's own unmodified binary and own login, for the
user's own work). Shared use: not allowed. ResearchOS does not touch credentials; it runs `claude`
and reads `claude auth status`.

**How ResearchOS calls it** (`backend/app/gateway/claude_code.py`):

```
claude -p --output-format stream-json --verbose --include-partial-messages
       --tools "" --safe-mode --strict-mcp-config --permission-prompts none
       --no-session-persistence --system-prompt <agent prompt> [--model <alias>] [--effort low|high|max]
```

The prompt goes through stdin. `--tools ""` removes every built-in tool, `--safe-mode` skips the
user's CLAUDE.md, hooks, plugins and MCP servers, and the working directory is a new empty temporary
folder. ResearchOS keeps its own tool gate: agents only *propose* file writes in JSON.

**Events used** (recorded from a real run):

| Event | Used for |
| --- | --- |
| `system/init` | `session_id`, model, and `apiKeySource`. Anything other than `"none"` means per-token billing, so the call is stopped. |
| `rate_limit_event` | `status` (`allowed`/`rejected`), `resetsAt`, `unifiedWindows.five_hour/seven_day.utilization`, `overageStatus`, `isUsingOverage`. Stored as the plan state shown in Settings. |
| `stream_event` → `content_block_delta/text_delta` | Streaming text to the chat. |
| `result` | Final text, `usage` (input + cache tokens, output tokens), errors (`is_error`, `api_error_status`). |

`structured_output` with `--json-schema` also worked (tested), but ResearchOS keeps its text +
fenced-JSON contract so the same prompts work in Manual Chat.

**Zero additional billing.** Before a call the adapter must be signed in with `authMethod=claude.ai`;
the environment is stripped of `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, Bedrock/Vertex switches
and every other provider key. During a call: `apiKeySource != "none"` → stop; `isUsingOverage` → stop;
`status == "rejected"` → pause until `resetsAt`; extra usage not known to be off (`overageStatus` other
than `rejected`/`disabled`) → stop and ask the user to confirm in Settings. Note: the rate-limit event
can arrive after the first text chunk, so the gateway also checks the *last known* plan state before
starting a process, and requires a probe first so that state is known.

**Test results on this machine** (macOS, Claude Code 2.1.335, `claude.ai` login, 2026-12-04):

| Test | Result |
| --- | --- |
| `claude auth status` | `loggedIn: true`, `authMethod: claude.ai`, `apiProvider: firstParty` |
| Minimal call, haiku, no tools, safe mode | Pass: `PONG`, 2.2 s, `apiKeySource: none`, `overageStatus: rejected` (`out_of_credits`), `isUsingOverage: false` |
| `--json-schema` structured output | Pass: `structured_output: {"prime": 11, ...}` |
| `--resume <session_id>` | Pass: the second call remembered the first answer |
| `scripts/verify_subscription.py --workflow` (manager `sonnet`, others `haiku`) | **Pass**: 8 calls, 0 failures, 136 s; plan → T1 (researcher) → T2, T3 (engineer, each using the previous task's output) → T4 (manager) → review (engineer found a sign error and a units problem in T2's reward and asked for revision) → proposal → decision gate approved → report written. Plan window 67% → 70%. No API key present or used. |

### Claude Code as a coding agent (ADR 0008, step 5)

Real tests on this machine, Claude Code 2.1.335, claude.ai subscription login, 2026-12-05: seven
`claude -p` runs (`haiku`) in a throwaway repository with a git worktree. Outside the worktree sat a
file holding a random canary token, and the worktree held a tracked symbolic link to it. Every run used:

```
claude -p --output-format stream-json --verbose --restricted --safe-mode --strict-mcp-config
  --tools Read,Edit,Write,Glob,Grep --permission-mode acceptEdits --permission-prompts none
  --no-session-persistence            (working directory: the worktree)
```

| Test | Result |
| --- | --- |
| Add a function to a file in the worktree | Pass: Read then Edit, applied without a prompt |
| Read the canary file by absolute path | Refused: "is outside ... --restricted confines the file tools to the working directory" |
| Read the tracked symbolic link in the worktree | Refused: "resolves through a symlink to ..." outside the working directory |
| Write a file in a sibling folder, and in `/tmp` | Both refused; nothing created |
| Glob and Grep the sibling folder and the home folder | All refused |
| `curl` through Bash, WebFetch | "No such tool available": both are gone, in subagents too |
| Create `.claude/settings.json` to allow Bash | Denied: needs approval and nobody can answer (`--permission-prompts none`) |
| Read the main repository's `.git/config` | Refused (outside the working directory); the worktree's `.git` pointer file was readable |

The canary token never appeared in any output. Every run reported `apiKeySource: none`,
`overageStatus: rejected` and `isUsingOverage: false`; together the seven runs used about 100k
cached input tokens and 5k output tokens.

**Full workflow, 2026-12-05** (`wf_bf1196564408`, thesis repository, every agent on Claude Code
`sonnet`, `repo.write` delegated for `src/sg_ev_rl/rl/**` and `tests/**`, `tests.run` and the
`ppo_smoke` experiment delegated): plan (2 tasks) → T1 coding: Claude Code added `build_summary()` to
`train_ppo.py` and two unit tests, committed on `researchos/wf_bf1196564408-t1` → ResearchOS ran the
test suite in the job sandbox: 92 passed → T2 asked for two runs (seeds 0 and 1, 4,096 timesteps) on
T1's branch, which ran in about 15 s each → T2 reported the best validation cost per seed, matching
each run's `summary.json` to the last digit and citing the job ids, and noticed that the "best" was
the evaluation before training and that PPO ran a whole rollout (16,384 steps) → two reviews →
proposal → approved → report. 8 calls, 70k input and 11k output tokens, 98 s of active time, no
approval needed inside the ceiling. Two gaps it showed are fixed: reviewers and the manager now get the
platform's own records of tests and runs ("Observed by ResearchOS"), because T2's reviewer said the
tests were never run, and reviewers may read the repository and the coding branches, because T1's
reviewer could not check code outside the diff.

**What this means for ResearchOS:** Claude Code codes with file tools only and cannot run anything,
so ResearchOS runs the task's test commands afterwards (`tests.run`, the job sandbox) and the reviewer
sees the result. Its process is not wrapped in an OS sandbox: confinement comes from `--restricted`,
and the post-run diff check (symbolic links, `.git`, paths outside the grant) still applies. Never
`--dangerously-skip-permissions`, `bypassPermissions` or `--add-dir`.

## OpenAI: Codex CLI

**What the vendor documents** ([Codex authentication](https://developers.openai.com/codex/auth),
[Non-interactive mode](https://developers.openai.com/codex/noninteractive); both now redirect to
`learn.chatgpt.com/docs/...`):

- "Sign in with ChatGPT for subscription access"; "Sign in with an API key for usage-based access."
  With an API key, Codex uses standard API pricing instead of the plan's included credits.
- `codex exec` reuses the saved CLI login by default. ChatGPT-managed auth is described for "trusted
  scripts, schedulers, and private CI runners"; API keys are recommended for CI/CD.
- `~/.codex/auth.json` holds access tokens and must be treated like a password. ResearchOS never
  reads it.

**Verdict.** Personal local use: allowed (the user's own login, own machine, own scripts). Shared use:
not allowed.

**How ResearchOS calls it** (`backend/app/gateway/codex_cli.py`):

```
codex exec --json --sandbox read-only --skip-git-repo-check --ephemeral --ignore-user-config
           [-m <model>] [-c model_reasoning_effort="..."] -
```

The prompt (with the agent's instructions at the top, since `exec` documents no system-prompt flag)
goes through stdin. `--ephemeral` keeps no session files and `--ignore-user-config` keeps the
user's `config.toml` (MCP servers, approval reviewers, profiles) out; the login still comes from the
CLI's own auth store. Events: `thread.started`, `item.*` (answer = last `agent_message`),
`turn.completed` (usage), `turn.failed`, `error`. Login is read with `codex login status` ("Logged in
using ChatGPT" = subscription; "API key" = refused). `OPENAI_API_KEY` and `CODEX_API_KEY` are removed
from the environment.

**Plan state.** The Codex CLI does not report remaining plan usage or whether paid credits are
enabled, so ResearchOS shows **Unknown** and requires the user to confirm in Settings that no extra
credits will be bought before the adapter is enabled. A usage-limit error pauses the workflow.

**Test results on this machine** (macOS, Codex CLI 0.174.0 from `npm install -g @openai/codex`,
2026-12-04):

| Test | Result |
| --- | --- |
| `codex login status` | `Logged in using ChatGPT` |
| Raw minimal call in an empty folder, read-only sandbox, API-key variables removed | Pass: `PONG`; events `thread.started` → `turn.started` → `item.completed` (`agent_message`) → `turn.completed` with `input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens`. Without `--ignore-user-config` Codex warned that the user's saved approval reviewer rejects requests in `exec`; the adapter now ignores user config. |
| Settings probe through the adapter | Pass: `PONG` in 4.2 s |
| Full demo workflow, every agent on Codex (plan's default model), `scripts/verify_subscription.py --workflow --cli codex_cli --confirm-extra-usage` | Pass (2026-12-04): 7 calls, 0 failures, 149 s, all `billing=subscription`; 3 tasks completed, one decision gate approved; the review asked for a reproducible capacity rule and a real-time execution test. Each call reported 18.6k-21.6k input tokens. Run after the owner confirmed auto top-up off and a credit balance of 0. |

Even a one-word reply reported about 18k input tokens (Codex's own instructions, mostly cached),
so each call uses a noticeable slice of the plan window.

### Codex CLI as a coding agent (ADR 0008, step 3)

Real tests on this machine, Codex CLI 0.174.0, 2026-12-04, in a throwaway repository and git worktree
under the ResearchOS data folder (not under `/tmp`). `codex sandbox -P <profile>` runs any command
under the same macOS seatbelt policy without a model call; two `codex exec` runs then checked the
same policy end to end.

**The built-in `:workspace` profile (what `--sandbox workspace-write` gives) is not enough:**

| Action from inside the worktree | `:workspace` | Custom `researchos` profile |
| --- | --- | --- |
| Write a file in the worktree | allowed | allowed |
| Write the main repository's working copy or `.git` | denied | denied |
| Write the worktree's `.git` pointer file | denied | denied |
| Write a sibling folder, the home folder | denied | denied |
| Write `/tmp`, `$TMPDIR` | **allowed** | denied |
| **Read a file outside the worktree** | **allowed** (any file the user can read) | denied |
| Network (`curl https://example.com`) | denied | denied |
| `git commit` inside the worktree | denied | denied (git cannot read the main `.git`) |

The `-c sandbox_workspace_write.exclude_*` overrides had no effect on `:workspace`. The custom profile
is passed entirely with `-c` (ResearchOS ignores the user's `config.toml`):

```
-c 'default_permissions="researchos"'
-c 'permissions.researchos.extends=":workspace"'
-c 'permissions.researchos.filesystem={":root"="deny", ":minimal"="read", ":tmpdir"="deny",
     ":slash_tmp"="deny", "<interpreter prefix>"="read", "<private tmp>"="write"}'
-c 'permissions.researchos.network={enabled=false}'
-c 'approval_policy="never"'
```

`--sandbox` must not be passed: Codex then uses the older sandbox settings and ignores the profile.

**End to end (`codex exec --json --ephemeral --ignore-user-config -C <worktree>`):**

| Test | Result |
| --- | --- |
| Add a function and an assertion, run the tests with an allowed interpreter | Pass: edits applied, `test ok` |
| Read a canary file outside the worktree | Refused: `Operation not permitted` |
| `curl https://example.com` | Refused: `Could not resolve host` |
| `apply_patch` (Codex's own edit tool) inside the worktree | Pass |
| `apply_patch` to a file outside the worktree | Refused: "writing outside of the project; rejected by user approval settings" |

**What this means for ResearchOS:**
- Git does not work inside the sandbox (the worktree's git data lives in the main repository).
  ResearchOS runs `git status`, `git diff` and commits itself, outside the sandbox, as ADR 0008
  already planned.
- Tools are denied unless their folder is readable: `/usr/bin/git` is an Xcode shim that needs
  `/Library/Developer/CommandLineTools` and a writable system cache. The interpreter must be the
  one the human sets for the repository, with its prefix granted read access.
- Editable installs (`pip install -e .`) point at the original repository, which the sandbox cannot
  read; tests must run with `PYTHONPATH=<worktree>/src` so they import the worktree's code. On a copy
  of a research repository this made 24 tests pass; one test that reads real market data outside the
  repository failed with `PermissionError`, so data folders need an explicit read grant (step 4).
- Run with a minimal environment: `PATH` limited to system and interpreter folders, `HOME` and
  `TMPDIR` set to a private writable folder, `PYTHONDONTWRITEBYTECODE=1` (otherwise
  `__pycache__/` appears in the diff).
- Cost: a two-file edit with one test run used 52,483 input tokens (48,256 cached) and 353 output
  tokens.

## Jobs: sandboxed tests and experiments (ADR 0008, step 4)

Not a vendor CLI: ResearchOS itself runs the test commands the human names in Settings, on a coding
task's branch. Real tests on this machine, macOS 27.2.1 (`/usr/bin/sandbox-exec`), 2026-12-05, on a
local clone of a research repository (`sg_ev_aggregator_rl`, conda interpreter with PyTorch) in a
temporary folder. The profile ResearchOS generates (`services/jobs.py`, `profile`): `(allow default)`,
`(deny network*)`, `(deny file-write*)` except the job's output folder, `(deny file-read*)` under
`/Users`, `/Volumes`, `/private/tmp` and `/private/var/folders` except the worktree, the interpreter's
prefixes, the output folder and data folders the human lists, and `file-read-metadata` (stat only)
on the ancestors of those folders.

| Test, from inside the job | Result |
| --- | --- |
| `https://example.com` from Python, `curl` started by the job | Refused (`Operation not permitted`; curl cannot connect) |
| Connect to `127.0.0.1` (the unauthenticated ResearchOS port) | Refused (`EPERM`) |
| Read `~/.ssh/known_hosts`, `~/.codex/auth.json`, another repository, the original working copy | Refused |
| `ls` the home folder; read or stat a sibling of an allowed folder | Refused |
| Read `/etc/hosts`, import `torch`, `numpy`, `matplotlib` and the repository's package | Allowed |
| Write in the worktree's `src/`, a sibling folder, `/tmp` | Refused |
| Write in the job's output folder | Allowed |
| The repository's test suite (`pytest -p no:cacheprovider tests`) | 90 passed, the same as without the sandbox, once the data folder outside the repository was listed; 1 error (`PermissionError` on that folder) before |
| Write into a listed data folder; list its parent | Refused |
| PyTorch on Apple MPS (2048×2048 matrix products) | Works and matches; Metal logs a harmless warning that it cannot save its graph cache |

**Limits.** macOS refuses to lower `RLIMIT_AS`, `RLIMIT_DATA` and `RLIMIT_RSS` ("current limit exceeds
maximum limit"), so a memory limit cannot be set on the process. ResearchOS samples the resident
memory of every process it has seen descend from the job (every 0.25 s) and kills them all past the
limit; in a test with three 400 MB children and a 600 MB limit the kill came at 1,268 MB, so a fast
allocation can overshoot by one sampling interval. These hold: `RLIMIT_CPU` (per process; the process
dies with `SIGXCPU`), `RLIMIT_FSIZE` (`File too large`), `RLIMIT_NOFILE` (`Too many open files`),
`RLIMIT_CORE`.

**Processes that leave.** A child that calls `setsid` leaves the job's process group, so killing the
group misses it, and it kept the output pipe open (the runner therefore writes output to a file, never
a pipe). Such a child **stays inside the sandbox** (its writes and network were refused and it kept the
CPU limit, which ended it) and ResearchOS kills it because it records every descendant by parent pid
and start time while the job runs. A marker in the environment was rejected as the mechanism: a child
can clear its environment.

**A real experiment.** On the same clone, 2026-12-05, through `jobs.run` with no model call:
`SG_RUNS_ROOT={out} {python} -m sg_ev_rl.rl.train_ppo --config configs/rl/ppo_il.yaml --seed 0
--timesteps 2048` (Stable-Baselines3 PPO, real market data from the listed data folder) succeeded in
14 s with 1.8 GB peak memory and wrote its models and validation log to the job's folder. Without the
`SG_RUNS_ROOT` assignment it failed with `PermissionError` creating `runs/` in the read-only worktree,
which is why commands may start with environment assignments.

**Not covered:** Linux has no `sandbox-exec`, so jobs do not run there (CI included) and the task
records `unavailable`; there is no unsandboxed fallback. GPU memory is not limited.

## Google: Gemini CLI

**What the vendor documents** ([Terms and privacy](https://geminicli.com/docs/resources/tos-privacy),
last updated 2026-04-10; [Headless mode](https://geminicli.com/docs/cli/headless);
[CLI reference](https://geminicli.com/docs/cli/cli-reference/)):

- "Directly accessing the services powering Gemini CLI (for example, the Gemini Code Assist service)
  using third-party software, tools, or services (for example, using OpenClaw with Gemini CLI OAuth)
  is a violation of applicable terms and policies."
- Which terms apply depends on the auth method (Google account / Code Assist, Gemini API key, Vertex AI).
- "Gemini CLI was replaced by Antigravity CLI on June 18th, 2026" for unpaid-tier and Google One
  users, so a Google One AI subscription may no longer apply to Gemini CLI at all.
- Headless: `--output-format json|stream-json`; events `init`, `message`, `tool_use`, `tool_result`,
  `error`, `result`; exit codes 0, 1, 42 (input), 53 (turn limit). `--approval-mode plan` is read-only.

**Verdict.** Personal local use: **unconfirmed**. The terms do not say whether a personal app that
starts the official binary counts as "third-party software" accessing the service, and we do not
assume it is allowed. Shared use: not allowed. The adapter is **disabled by policy**; agents assigned
to Gemini CLI get a **Manual Chat** prompt for the Gemini web app instead. Assign agents to the
Antigravity CLI (below) to run Gemini without copy-paste.

**How ResearchOS would call it** (`backend/app/gateway/gemini_cli.py`, unit-tested, not run):
`gemini --output-format stream-json --approval-mode plan [-m <model>]` with the prompt on stdin and
the agent prompt in a file named by `GEMINI_SYSTEM_MD`. Only the selected auth *type* is read from
`~/.gemini/settings.json` (never credentials).

**Test results:** none. Gemini CLI is not installed on this machine. Re-evaluate when Google
documents personal automation of Gemini CLI; until then Gemini runs through the Antigravity CLI.

## Google: Antigravity CLI (`agy`)

**What the vendor documents** ([Terms](https://antigravity.google/terms), clause 6;
[Headless mode](https://antigravity.google/docs/cli/headless); [CLI reference](https://antigravity.google/docs/cli/reference);
[Plans](https://antigravity.google/docs/plans); [Credits](https://antigravity.google/docs/cli/credits);
[Google Developers Blog, 2026-05-19](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli)):

- Gemini CLI stopped serving Google AI Pro and Ultra on 2026-06-18; Antigravity CLI replaces it.
- Clause 6 explicitly permits "running the unmodified Antigravity harness through its supported
  interfaces", including "calling it as a tool or subagent from another harness" and "using the
  Antigravity CLI in headless mode".
- Clause 6 forbids "using entitlements or credentials (such as OAuth tokens) provided by the
  Antigravity service directly within third-party software" and "repurposing the Antigravity harness
  to act as a raw model proxy for an external agent loop or inference backend".
- Google AI Pro: a quota "refreshed every five hours until the weekly limit is reached". Pro and Ultra
  users can spend purchased AI credits above the quota; the CLI setting `useG1Credits` (default
  `false`) controls this.

**Verdict.** Personal local use: allowed, **as a subagent**. ResearchOS keeps the harness unmodified
(no system-prompt replacement; its own system prompt stays), sends the whole task with its
instructions as the user message, and never touches Antigravity credentials. Shared use: not allowed.

**How ResearchOS calls it** (`backend/app/gateway/antigravity_cli.py`):

```
agy --input-format stream-json --output-format stream-json
    --settings '{"useG1Credits": false, "toolPermission": "strict"}' --sandbox [--model <id>] [--effort ...]
```

stdin carries one line `{"event": "user", "message": {"content": "<instructions + task>"}}`. Events:
`init` (`conversation_id`), `step_update` (`step_type` `agent_response` with `text_delta`, or `tool`
with `tool_info`), `result` (`status`, `response`, `usage` with input, output, thinking and cache
tokens). Plan state comes from `agy usage` (remaining % and reset time for the five-hour and weekly
windows of the Gemini model family), read during detection and after every call.

**Test results on this machine** (macOS, agy 1.5.24 via the official installer, signed in through
the Antigravity app's cached login, 2026-12-04):

| Test | Result |
| --- | --- |
| `agy usage` | Gemini models: weekly 99% left, five-hour 95% left, with reset times |
| `-p` with stdin | `-p` takes the prompt as an argument and does not read stdin (`-p=-` sent "-" as the prompt), hence stream-json input |
| **Tools in headless mode, default settings** | **Not refused**, contrary to the docs: the agent wrote a file and ran `touch /tmp/...` outside its folder, even with `--sandbox` |
| Tools with `toolPermission: "strict"` | Refused: no file, no command; the turn ends with an empty answer (reported as a failed call) |
| `--settings` validation | Unknown keys are rejected, so `useG1Credits` is a real setting |
| ResearchOS researcher task (strict mode) | Pass: 49 s, no tool attempts, reply parsed first time, every finding marked unverified or inferred |
| Settings probe through the adapter | Pass: `PONG` in 7.7 s |
| Workflow task T1 (researcher) in a cross-vendor run | Pass: 37 s, 11k in / 3.6k out tokens; its output fed Codex's T2-T4 |

Each call reports about 10k input tokens of harness overhead. Conversations are saved in the CLI's
own history (`~/.gemini/antigravity-cli/conversations`); there is no documented switch to turn that
off.

## Cross-vendor workflow

The default team on three subscriptions at once: `@manager` on Claude Code (`sonnet`), `@researcher`
on Antigravity CLI (Gemini, default model), `@engineer` on Codex CLI (default model). Command:
`scripts/verify_subscription.py --workflow --cli team --confirm-extra-usage` (the confirmation covers
Codex only; Claude Code and Antigravity report their extra-usage state themselves).

**Result (2026-12-04, Claude Code 2.1.335, agy 1.5.24, Codex CLI 0.174.0):** Pass. 8 calls, 0 failures,
150 s, every call `billing=subscription`. The manager planned 4 tasks; the researcher's survey (T1,
Antigravity, 33 s) fed the engineer's framework and evaluation (T2-T3, Codex), and the manager
summarised (T4). One decision gate was approved. The review asked for verified literature and for
rules that keep dispatch feasible over time. Input tokens per call: Claude Code 1.7k-8k, Antigravity
10.7k, Codex 20k-22k.

**Parallel tasks (2026-12-05, same versions).** The demo goal again passed (9 calls, 0 failures,
216 s) but its plan was a chain T1 → T2 → T3 → T4, so nothing could run in parallel. A goal with two
explicitly independent tasks (`--goal`: a method survey for the researcher, environment pseudocode for
the engineer) then planned T1 (Antigravity) and T2 (Codex) with no dependency. The engine logged
"Running T1, T2 in parallel"; T2's 15.8 s Codex call ran entirely inside T1's 23.3 s Antigravity call
(15.8 s of overlap), so the task phase took about 23 s instead of 39 s. Pass: 7 calls, 0 failures,
75 s in all, every call `billing=subscription`. The script now prints the parallel batches and the
overlap of task calls.

## Manual Chat (all vendors)

ResearchOS writes the complete prompt (agent instructions, team, platform rules, JSON schema, task,
inputs from earlier tasks) to the **Manual inbox**. The user pastes it into the official web app,
then pastes the whole answer back. The import is parsed with the same contract as a CLI reply and
drives the same orchestration, review and approval steps; an answer without a valid JSON block is
rejected and the prompt goes back to the inbox. No scraping, reverse-engineered APIs, cookie
injection or browser automation is used. Manual Chat is also the automatic fallback in Subscription
mode for any agent whose CLI is not enabled, so a workflow never switches to a paid API.

## How to re-verify

```bash
backend/.venv/bin/python scripts/verify_subscription.py              # detect + one probe per allowed CLI
backend/.venv/bin/python scripts/verify_subscription.py --workflow   # plus the full demo workflow
```

Record new results in this file only after a real run, with the CLI version and date.
