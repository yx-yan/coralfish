# ADR 0008: Repository access, coding and experiments under a human-set permission ceiling

- Status: Accepted (all five steps implemented, 2026-12-05)
- Date: 2026-12-04
- Amends: [ADR 0005](0005-structured-output-and-backend-gating.md) (tool gate),
  [ADR 0007](0007-subscription-first-cli-gateway.md) decision 7 (CLI built-in tools stay off)

## Context

The first real run on a research repository (`sg_ev_aggregator_rl`, workflow `wf_31155ac4bc27`,
2026-12-04) produced a sound experiment plan but showed what the platform cannot do yet:

- Agents saw only five uploaded files of at most 20 KB each. They could not read the code they were
  designing changes for, or the literature survey that already exists in the repository.
- Agents cannot write code or run anything. `shell.exec` is disabled, and every CLI runs with its
  built-in tools off in an empty temporary folder.
- Every result therefore ends as a proposal that the human must implement and run by hand.

The owner wants agents to read the repository, write code and run experiments. The owner, or the
manager agent, decides which permissions each piece of work gets.

The manager is a language model. ResearchOS's core rule is that permissions are enforced in code
and never decided by prompt text, because model output can be steered by injected content: a README,
a paper or a tool result can contain instructions. A manager with unlimited power to grant
permissions would break that rule. So the manager may only hand out permissions inside limits that
the human sets, and the code checks every grant.

## Decision

### 1. Two layers: a ceiling set by the human, grants made by the manager

**Ceiling.** Each project that attaches a repository has a permission ceiling. Only the human edits
it, in Settings. Each capability has one of three levels:

| Level | Meaning |
| --- | --- |
| `off` | Never available. Requests are refused, with no approval prompt. |
| `ask` | Every use needs the human's approval (today's `gated`). |
| `delegate` | The manager may grant it to a task within the stated scope. No approval per use. |

**Grants.** When the manager plans, each task may carry a `permissions` list: capability names with
scopes, for example `repo.write: ["src/sg_ev_rl/rl/**"]` or `experiment.run: ["train_ppo"]`. The
engine validates every grant against the ceiling when the plan is saved:

- A grant inside a `delegate` capability and its scope is stored on the task.
- A grant on an `ask` capability, or outside the delegated scope, becomes a pending approval. The
  human sees what was asked, by whom, for which task and why. The task waits until the decision.
- A grant on an `off` capability is refused and recorded in the activity log.

Grants are data checked by code. A task's prompt shows its grants so the agent knows its limits, but
the prompt never confers a permission. The human can also edit a task's grants directly.

### 2. Capabilities

| Capability | Scope | Default level | Enforced by |
| --- | --- | --- | --- |
| `repo.read` | path globs (default: whole repo minus `.git`, `.env*`, secrets patterns) | `delegate` | `RepoView.resolve`, same rules as `Workspace.resolve` |
| `repo.write` | path globs | `ask` | worktree isolation and a post-run diff check (section 4) |
| `tests.run` | named commands from the project config | `delegate` | `JobRunner` allowlist |
| `experiment.run` | named commands from the project config | `ask` | `JobRunner` allowlist and limits (section 5) |
| `network` | none | `off` | process sandbox |
| `git.merge`, `git.push` | none | always human, outside ResearchOS | not offered |

The owner raises a level when trust grows, for example `repo.write` to `delegate` for `src/**` and
`tests/**`. No capability can be raised above what the code supports: there is no way to grant
network access, writes outside the worktree, or a merge.

### 3. Attaching a repository (read-only)

A project may attach one local git repository by absolute path. ResearchOS never copies or moves it.

- Read access goes through a `RepoView`, with the same confinement as `Workspace`: relative paths,
  no `..`, no symlinks out of the repository, and deny patterns for `.git/`, `.env*`, key files and
  anything ignored by the repository's `.gitignore` (data and run outputs are read through
  `experiment` results instead).
- Agents get `repo.list`, `repo.read_file` and `repo.search` (fixed-string search, capped results)
  as ResearchOS tools. These replace the five-file limit for attached repositories.
- Reading needs more than one turn: an agent reads, then decides. ResearchOS adds a bounded
  read loop: a reply may contain read-only tool calls; the engine runs them and sends the results in
  a follow-up turn, up to a per-task limit (default 8 rounds), counted in the workflow's call budget.
  The roadmap lists this as multi-turn tool calling.

### 4. Writing code: vendor coding agents inside an isolated worktree

Code is written by the vendor CLIs acting as coding agents (Codex, Claude Code). They read, edit and
run tests far better than a ResearchOS-only tool loop could.

- **Isolation.** For a task with a `repo.write` grant, ResearchOS creates a git worktree from the
  attached repository's `HEAD` on a new branch `researchos/<workflow>-<task>`, under the ResearchOS
  data directory. The owner's working copy and branches are never touched. Uncommitted changes in
  the owner's working copy are not in the worktree; the UI says so.
- **CLI built-in tools on, for this task only.** The CLI starts with the worktree as its working
  directory and its own sandbox and permission flags limited to editing files there and running the
  granted test commands, with network off. The exact flags (for example Codex `--sandbox
  workspace-write`, Claude Code tool allowlists) are recorded in `docs/provider-compatibility.md`
  only after a real test shows that they hold, as ADR 0007 requires. Antigravity keeps
  `toolPermission: "strict"` and is not used for coding until a real test shows a safe mode.
- **The code check does not trust the CLI sandbox.** After the CLI exits, ResearchOS runs
  `git status` and `git diff` in the worktree. A change outside the granted path globs, a new
  symlink, a change under `.git/` or a binary over a size limit fails the task. The offending changes
  are discarded and reported. Allowed changes are committed on the task branch with a message that
  names the workflow, task and agent.
- **Review and merge.** Peer review receives the diff (every task is reviewed by someone other
  than its author; see `docs/architecture.md`). The final report lists the branch and the command to inspect it. Merging is
  always done by the human with git, outside ResearchOS.

### 5. Running tests and experiments: ResearchOS jobs

Commands run as ResearchOS jobs, never as free-form shell.

- **Allowlist.** The project config names each command with an argv template, for example
  `train_ppo: ["{python}", "-m", "sg_ev_rl.experiments.train_ppo", "--config", "{config}"]`.
  Placeholders accept only values that match declared patterns (a config path under `configs/`, a
  seed integer). Agents request a named command with arguments; they never send a shell string.
  `{python}` is the interpreter that the human sets for the repository (for example its conda
  environment).
- **Limits.** Each job has a wall-clock limit, a CPU-time and memory limit (`setrlimit`), its own
  process group, a cleaned environment, the worktree as working directory, and output written to
  `runs/researchos/<job>/` inside the worktree. Network is denied by the process sandbox. The macOS
  mechanism is chosen after a real test; containers stay an option for later.
- **Long runs.** Jobs run in the background and are stored in the database (queued, running,
  succeeded, failed, cancelled, interrupted), with streamed logs and resource use. A task that
  starts a job waits as a database state, like an approval. The human can cancel any job. After a
  ResearchOS restart, a job that was running is marked `interrupted` and is never resumed silently.
- **Results.** Agents read job logs and output files through `repo.read_file` on the worktree, and
  findings cite the job id. Numbers that did not come from a job or an attached file stay marked
  unverified.

### 6. Audit

Every grant, refused grant, approval, worktree, diff check, commit and job is written to the
activity log with the workflow, task and agent. The task view shows its grants, its diff and its
jobs.

## Implementation order

Each step is a separate pull request, usable on its own:

1. Attach a repository read-only: `RepoView`, `repo.*` read tools, the bounded read loop, UI to
   attach and browse.
2. Permission ceiling and task grants: data model, Settings UI, grant validation at plan time,
   approvals for `ask` grants. No new capability is usable yet beyond `repo.read`.
3. Worktrees and coding tasks on one CLI (Codex first), with the diff check, after a real test of
   its sandbox flags.
4. The job runner for `tests.run` and `experiment.run`, after a real test of the macOS sandbox
   and limits.
5. Claude Code as a second coding CLI; UI for diffs, branches and jobs.

## Consequences

- ADR 0007 decision 7 becomes: CLI built-in tools stay off, except for a task with a `repo.write`
  grant, which runs inside its worktree under the checks in section 4. `AGENTS.md` is updated with
  step 3.
- The security model gains two enforcement points that do not depend on any model or vendor: grant
  validation against the ceiling, and the diff check after a coding task.
- Coding and experiments use plan limits much faster than text tasks, and long experiments use the
  owner's machine for hours. Call budgets and job limits apply, and the dashboard shows both.
- An injected instruction can at most make an agent misuse permissions the human already
  delegated, inside the delegated paths, without network. Keeping `repo.write` and
  `experiment.run` at `ask` until the owner trusts a setup keeps that risk small.
- ResearchOS stays local-only and single-user. None of this is safe to expose on a network, which
  `SECURITY.md` already states.

## Addendum (2026-12-04): what confines Codex

Real tests before step 3 (details and commands in `docs/provider-compatibility.md`):

- Codex's built-in `workspace-write` sandbox confines writes and network but **not reads**: a coding
  agent could read any file the user can read, and write `/tmp`. ResearchOS therefore passes a custom
  permission profile with `-c` (`:root` deny, `:minimal` read, temp folders denied, network off, read
  for the interpreter's prefix, write for a private temp folder) and `approval_policy="never"`, and
  never `--sandbox`, which would override the profile.
- With that profile Codex could edit and test code in the worktree, and was refused when reading a
  file outside it, writing outside it (shell and `apply_patch`) and reaching the network.
- Git does not work inside the sandbox, which matches section 4: ResearchOS inspects and commits.
- Each repository needs a human-set interpreter (read access to its prefix) and, for editable
  installs, `PYTHONPATH` pointing at the worktree. Data folders outside the repository need an
  explicit read grant, which belongs to step 4.

## Addendum (2026-12-05): what confines jobs

Real tests before step 4 (details in `docs/provider-compatibility.md`, "Jobs"):

- `sandbox-exec` with a generated profile holds on macOS 27: no network (loopback included), reads
  denied under `/Users`, `/Volumes` and the temp folders except the worktree, the interpreter's prefix,
  the job's folder and data folders the human lists, writes only in the job's folder. A research
  repository's full test suite and PyTorch on MPS run unchanged inside it. This answers the open
  question on network denial for jobs.
- macOS refuses memory rlimits, so the memory limit is a watchdog over every process seen descending
  from the job, which also kills children that left the process group. CPU time, file size and open
  files use rlimits.
- Job output goes to the ResearchOS data folder (`data/jobs/...`), not `runs/researchos/` inside the
  worktree as section 5 first said: the worktree stays read-only for jobs, so a job cannot change the
  code that was checked and committed.
- Step 4 is split. First part (done): `tests.run`, where agents choose a command name and never
  arguments, run synchronously after a coding task's commit. Second part (done 2026-12-05):
  `experiment.run`, below.

## Addendum (2026-12-05): experiments

- **Templates instead of patterns.** The human writes each experiment as a command line with typed
  placeholders (`{seed:int}`, `{lr:float}`, `{tag:word}`, `{algo:choice:ppo|sac}`,
  `{config:path:configs/}`, and `{out}` for the run's output folder). Agents give only the values;
  code checks each against its type (a path must be a regular file under the folder on the branch the
  run uses, without `..` or symbolic links) and builds the argv. Free-form regular expressions were
  rejected: they are easy to get wrong in a way that lets an argument become an option.
- **Environment assignments.** A real training script (`sg_ev_rl.rl.train_ppo`) chooses its output
  folder from an environment variable, and wrote into the read-only worktree without it. A command may
  therefore start with `NAME=value` assignments set by the human; values may use only `{out}`, and the
  variables ResearchOS sets for the sandbox (`PATH`, `HOME`, `PYTHONPATH`, `DYLD_*`, ...) cannot be
  replaced.
- **`ask` is per run.** At plan time an `experiment.run` request inside the ceiling's command names is
  granted without asking; every run the agent then requests waits for the human with its exact argv.
  Asking at plan time as well would ask twice for one decision.
- **Where runs happen.** A task that depends on a coding task runs on that task's committed branch;
  otherwise on a detached worktree at the repository's `HEAD`. A task may not both change code and
  run experiments.
- **Waiting.** The task and the workflow wait in `waiting_job`, a database state. Jobs run one at a
  time; when every job of the task's latest round has ended (any final status, including `rejected`,
  `cancelled` and `interrupted`), the task continues with each job's status, the end of its log and its
  small text output files, marked untrusted. A task gets at most three rounds of runs.

## Open questions

- Which CLI flags confine Claude Code to a worktree without network: answered by real tests on
  2026-12-05. `--restricted` with the file tools only (`Read,Edit,Write,Glob,Grep`), `acceptEdits`
  and `--permission-prompts none`: reads, writes and searches outside the working directory are
  refused (symbolic links that lead out included), Bash and web tools do not exist, and writes to its
  own settings are denied. Claude Code therefore never runs commands; ResearchOS runs the task's tests
  in the job sandbox afterwards. Details in `docs/provider-compatibility.md`.
- How to deny network to jobs on macOS: answered above (`sandbox-exec`, deprecated but working on
  macOS 27; re-test after each macOS upgrade).
- Whether GPU (Apple MPS) jobs need different limits. MPS works inside the sandbox; its memory is not
  limited.
