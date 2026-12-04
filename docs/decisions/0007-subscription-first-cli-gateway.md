# ADR 0007: Subscription-first: official CLIs through a local Agent Gateway, Manual Chat fallback

- Status: Accepted
- Date: 2026-12-04
- Supersedes: [ADR 0004](0004-api-keys-only-no-subscription-adapters.md)

## Context

The owner pays for ChatGPT, Claude and Gemini subscriptions and does not want to buy API credit or
depend on per-token billing. ADR 0004 ruled out subscription use after reading the vendors' terms
from the angle of *third-party products*. Re-reading them for the narrower case of *one person
running the vendor's own CLI on their own machine* (see `docs/provider-compatibility.md`):

- Anthropic explicitly does not prevent an end user from signing in to the unmodified Claude Code
  binary with their own subscription; it forbids routing other users' requests through plan
  credentials and collecting or intermediating credentials.
- OpenAI documents ChatGPT sign-in for Codex and reuse of the saved login by `codex exec` in trusted
  scripts.
- Google forbids third-party software from accessing the services behind Gemini CLI with its OAuth
  credentials, and does not say whether starting the official binary from a personal app counts.

A real test on 2026-12-04 confirmed that `claude -p` with stream-json reports the auth source, the
plan windows and the extra-usage state, and that a full ResearchOS workflow runs on it.

## Decision

1. **Modes.** Subscription (main), Manual Chat, Mock, Local Model (planned, Ollama) and Paid API
   (optional extension, off unless `RESEARCHOS_ALLOW_PAID_API=true`). No mode ever falls back to a
   paid API.
2. **Local Agent Gateway** (`backend/app/gateway/`): one adapter per CLI (Claude Code, Codex, Gemini)
   behind the existing `ModelProvider` interface. Async subprocesses with argv lists only, prompt on
   stdin, own process group, empty temporary working directory, billing-related environment
   variables removed, the CLI's own structured event stream parsed.
3. **Enablement is evidence-based.** An adapter runs only if it is installed, its compliance verdict
   for this deployment is `allowed` (a code table with sources), the deployment is personal
   (loopback), the CLI reports a subscription login, a real probe passed on this machine, and extra
   paid usage is known to be off or was confirmed by the user.
4. **Zero additional billing.** API-key auth stops the call; extra usage in use stops the call; a
   plan limit pauses the workflow with all state saved until the window resets; unknown plan state
   is shown as Unknown and needs the user's confirmation.
5. **Manual Chat** is both a mode and the fallback for any agent whose CLI is not enabled: the prompt
   goes to an inbox, the human relays it through the official web app and imports the answer, which
   continues the workflow.
6. **No credentials.** ResearchOS never reads, stores or forwards OAuth tokens, cookies or session
   files; logins happen only in the vendors' own tools. No scraping, reverse-engineered APIs or
   browser automation.
7. CLI built-in tools stay off (`--tools ""`, read-only sandbox, plan mode). ResearchOS keeps its
   own backend-enforced tool gate (ADR 0005).

## Addendum (2026-12-04): Antigravity CLI

Gemini CLI no longer serves Google One plans; Antigravity CLI replaced it, and its terms explicitly
allow calling it as a subagent in headless mode. An `antigravity_cli` adapter was added. A real test
showed that headless mode ran tools (file write, shell command) despite the documentation, so the
adapter always passes `toolPermission: "strict"` and `useG1Credits: false`.

## Consequences

- Claude Code is the only adapter enabled today. Codex is ready but unverified here (not installed);
  Gemini CLI is disabled by policy, so Gemini work goes through Manual Chat.
- Subscription calls record tokens when the CLI reports them and an extra cost of $0.
- Plan limits are shared with the user's other use of the same subscription; workflows pause
  rather than fail when a limit is hit.
- A shared or hosted deployment cannot use subscriptions at all.
- If a vendor changes its terms or CLI events, the compliance table and adapter must be updated and
  re-verified with `scripts/verify_subscription.py`.
