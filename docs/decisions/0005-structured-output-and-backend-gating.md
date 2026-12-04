# ADR 0005: Agents propose actions in structured output; the backend decides

- Status: Accepted
- Date: 2026-12-04

## Decision

Every orchestration call asks the model to end its reply with one fenced JSON block whose schema
depends on the purpose (plan, task result, review, proposal, chat hand-off). Tool use is a list of
*proposed* calls inside that JSON. The engine validates the JSON with Pydantic and passes every
proposal to `ToolPolicy`, which returns `allow`, `approval` or `deny`. `ToolExecutor` refuses any
gated call unless the approval service passes `approved=True` after a human approved that exact
call (tool name and arguments are compared again at decision time).

## Why

- The same contract works for every provider and for the Mock provider, so the full workflow is
  testable offline.
- Permission checks never depend on model behaviour or prompt wording. A prompt-injected document
  can make an agent *propose* something, but cannot make the backend execute it.
- One-shot proposals keep each step a single, checkpointable model call.

## Consequences

- Agents cannot read a file and act on its contents within the same step. Referenced files are
  included in the prompt up front (wrapped as untrusted data). Multi-turn native tool calling is on
  the roadmap.
- A malformed reply counts as a retryable failure and is retried within the workflow's retry limit.
