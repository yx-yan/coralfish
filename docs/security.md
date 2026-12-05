# Security model

ResearchOS is a local, single-user tool. v0.1 has **no authentication** and must not be exposed to a
network. This page describes what is enforced in code and what is not.

## Network exposure

- The server binds to `127.0.0.1` by default and refuses to start on a non-loopback address unless
  `RESEARCHOS_CONTAINER=1` is set (the Docker image sets it; `docker-compose.yml` publishes the port
  on `127.0.0.1` only).
- `TrustedHostMiddleware` rejects requests whose `Host` header is not in
  `RESEARCHOS_ALLOWED_HOSTS` (DNS-rebinding protection). CORS allows only the local dev origins.
- Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and
  `Referrer-Policy: no-referrer`.

## Human approval is enforced by the backend

| Action | Default |
| --- | --- |
| Read a file in the project workspace | automatic |
| List, read or search the attached repository (read-only) | within the task's `repo.read` grant and the current ceiling (default: whole repository, delegated) |
| A permission the manager requests beyond the delegated ceiling | **approval** (`grant`) |
| Change code (coding task, Codex) | only with a `repo.write` grant; in the task's own worktree and branch; checked and committed outside the sandbox; merging is always yours |
| A permission on a capability that is `off` or not available yet | **denied** |
| Create a **new** draft note outside `documents/` | automatic |
| Write to `documents/` (formal documents) | **approval** |
| Overwrite any existing file | **approval** |
| `workspace.write_file` (formal write) | **approval** |
| Shell commands (`shell.exec`) | **disabled** (not implemented) |
| Any tool not in the catalogue, or not granted to the agent | **denied** |
| A research-direction decision at the end of a workflow | **approval** |

Agents only *propose* tool calls in structured output. `ToolPolicy` decides, and `ToolExecutor`
raises `ApprovalRequired` for a gated call unless the approval service passes `approved=True`. At
decision time the stored tool name and arguments are compared with the task's proposal again.
Tests: `backend/tests/test_security.py`, `backend/tests/test_workflow.py`.

Not implemented yet, and therefore impossible in v0.1: shell or code execution, package
installation, network calls from tools, sending email or messages, access to remote compute.

## File access

- Every path goes through `Workspace.resolve`: absolute paths, `..`, `~`, NUL bytes and **symbolic
  links anywhere in the path** are rejected, and the resolved target must stay inside the project's
  workspace root. Writes use `O_NOFOLLOW` and `O_EXCL` unless an overwrite was approved.
- Uploads keep only a sanitised base name. Downloads are served as `application/octet-stream`
  attachments so uploaded HTML/SVG never runs in the app's origin.
- Each project has its own workspace folder and every API query is filtered by project id.
- An attached repository is only ever read, through `RepoView.resolve` with the same rules. Agents
  see only the files `git ls-files` shows (tracked, or untracked and not ignored); `.git/`, `.env*`,
  key files and other secrets patterns are always hidden, symbolic links are not followed, and
  binary files are not read. The ResearchOS data folder cannot be attached. `RepoView` runs `git`
  with an argv list and a minimal environment.
- Test and experiment jobs (ADR 0008 step 4) run only commands the human named, as argv lists, under `sandbox-exec`.
  Agents choose a command and give typed values (integer, number, word, one of a list, a file under a
  folder); they never write a command line or set the environment. The sandbox:
  no network (loopback included), no reads under `/Users`, `/Volumes` or the temp folders except the
  worktree, the interpreter and data folders the human listed (never the home folder, a hidden folder
  in it, the repository's working copy or the ResearchOS data folder), and writes only in the job's
  output folder. Their output reaches the reviewer marked as untrusted. Real tests:
  `docs/provider-compatibility.md`, "Jobs".

## Untrusted content and prompt injection

- File contents included in prompts are wrapped in `<untrusted source="…">` tags (closing tags in
  the content are escaped) and every system prompt tells the model to treat them as data.
- More importantly, nothing a model writes can grant a permission: tool permissions come from the
  agent configuration and the policy table, and approvals come only from the human via the API.
- Markdown is rendered without raw HTML; links open with `rel="noreferrer noopener"`.

## Secrets

- API keys are read from the environment or a git-ignored `.env` (`pydantic.SecretStr`). The API
  exposes only whether each provider is configured. Keys are never sent to the browser or stored in
  the database.
- A logging filter replaces configured key values with `[REDACTED]`.
- `.gitignore` excludes `.env*` (except `.env.example`), `data/`, databases and key files.

## Subscription CLIs (Local Agent Gateway)

- ResearchOS never reads, stores or forwards OAuth tokens, cookies or session files. It runs the
  vendors' own status commands (`claude auth status`, `codex login status`) and reads only the
  selected auth *type* from the Gemini CLI settings. Sign-in happens only in the vendors' tools.
- CLIs are started with `asyncio.create_subprocess_exec` and an argv list (never a shell string),
  the prompt on stdin, an empty temporary working directory and their own process group. API keys
  and cloud-provider switches are removed from their environment, so a CLI cannot silently switch to
  per-token billing.
- CLI built-in tools are off: Claude Code with `--tools "" --safe-mode --strict-mcp-config
  --permission-prompts none`, Codex with `--sandbox read-only`, Gemini with `--approval-mode plan`.
  File writes still go only through ResearchOS's own approval gate. The exception is a coding task
  with a `repo.write` grant: Codex runs in its worktree under a custom permission profile, Claude Code
  under `--restricted` with file tools only (no commands, no web). Both were tested for real, and the
  diff check afterwards does not trust either.
- Subscription adapters are disabled in a shared deployment (`RESEARCHOS_DEPLOYMENT=shared` or a
  non-loopback host). ResearchOS exposes no general model API, so a subscription cannot be turned
  into a service for other people.
- Billing guard: API-key logins are refused, extra (paid) usage stops a call, plan limits pause the
  workflow, and an unknown billing state needs the user's confirmation. Details:
  [provider-compatibility.md](provider-compatibility.md).

## Data leaving your machine

In **Mock mode** nothing leaves the machine. In **Subscription mode** prompts, agent context,
project memory, referenced files and whatever an agent reads from an attached repository go to the vendor of each agent's CLI under your own account and
that vendor's terms. In **Manual Chat** nothing is sent automatically; you decide what to paste.
**Paid API mode** is off unless `RESEARCHOS_ALLOW_PAID_API=true`, and switching to it requires an
explicit acknowledgement (enforced by the API) that content is sent to the configured cloud
providers, which bill per token.

## Known limitations

- No authentication or multi-user access control. Anyone who can reach the port controls the app.
- The SQLite database and workspace files are stored unencrypted on disk.
- `data/` holds your conversation history, memory and files. Review it before sharing or backing it up anywhere.
- Rate limiting is not implemented.
- A job's memory limit is enforced by sampling, so a fast allocation can overshoot it briefly; GPU
  memory is not limited. Tracked files in a coding task's worktree are readable by its jobs and its
  coding agent, including files that `RepoView` hides from text tasks.

See also [SECURITY.md](../SECURITY.md) for reporting a vulnerability.
