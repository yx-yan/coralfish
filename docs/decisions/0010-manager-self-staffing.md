# ADR 0010: The Manager may propose new agents; the human approves and the code sets the limits

- Status: Accepted (2026-12-06)
- Date: 2026-12-06
- Builds on: [ADR 0005](0005-structured-output-and-backend-gating.md) (agents propose, the backend
  decides), [ADR 0008](0008-repository-access-coding-and-experiments.md) (the manager acts only
  inside limits the human sets)
- Part of: [the v2 redesign](../redesign-v2.md), step 1

## Context

A project's team is fixed by the human. New projects get three default agents (Manager, Research
Specialist, Engineer & Reviewer), and the human can add more on the Agents page. The Manager plans
the work and assigns each task to an agent by `@handle`, choosing from the enabled agents.

Two problems:

- The owner wants the Manager to build the team a goal needs. For example, it could add a data
  scout on a cheap model, or a critic on a different vendor for a second opinion, instead of
  forcing every task onto three generalists.
- Today a plan that names an unknown handle is handled silently. `phases.py` gives the task to the
  first non-manager agent, and the Manager, the human and the activity log never learn the
  assignment changed.

The Manager is a language model, and its input can carry injected instructions (a README, a paper,
a tool result). A Manager that could create agents freely could spend the owner's plan limits, pick
vendors the owner did not sign in to, or give new agents permissions. So, as with task permissions
in ADR 0008, the Manager may only **propose**, and the code decides what is allowed.

## Decision

### 1. Proposals in the plan

`prompts.Plan` gains `new_agents`, a list of at most 3 entries per plan:

```json
{ "name": "Data Scout", "handle": "scout", "role": "researcher",
  "cli": "antigravity_cli", "model": "flash", "reason": "Find grid datasets and check licences" }
```

Tasks in the same plan may be assigned to a proposed handle. The roster prompt tells the Manager
three things:

- which CLIs it may choose;
- which models each CLI allows;
- how many team slots remain.

### 2. Checks in code, before anything reaches the human

A proposal is dropped, with a visible system note, if any check fails:

| Check | Rule |
| --- | --- |
| Engine | **Subscription** mode: a CLI that is enabled in the Agent Gateway and whose login check passes. **Manual** mode: `manual` only. **Mock** mode: any CLI, simulated. **Paid API** mode: proposals are refused, so the Manager can never add per-token spending. |
| Model | In the allowlist for that CLI (`config/cli_models.json`, for example `opus`, `sonnet`, `haiku` for Claude Code; an empty value means the CLI default). Free model ids stay available to the human only. |
| Team size | Active agents (enabled, not archived, manager included) plus approved proposals ≤ `limits.team_max`, default 6. The human sets the limit. |
| Handle | Unique in the project, `[a-z0-9_]{2,20}`, not an existing or archived handle. |
| Role | `researcher`, `reviewer` or `custom`. Never `manager`: there is one Manager, and only the human changes it. |
| Tools and permissions | New agents get the default tool list. A proposal cannot carry tools, grants or a system prompt; the system prompt comes from the role's default. |

The Manager has no operation that edits, disables, archives or deletes an existing agent. Only the
human can do those.

### 3. The human approves, possibly a subset

- A plan whose proposals survive the checks creates one approval of a new kind, `staffing`. The
  workflow waits, as for every approval.
- The approval card lists each proposed agent: mark, name, engine and model, and the reason. The
  human can untick any of them; `DecisionBody` gains an optional `selection` list.
- **On approval:**
  - the selected agents are created;
  - tasks assigned to an unselected agent are re-assigned through rule 5;
  - the workflow continues.
- **On rejection:** no agent is created, and tasks for proposed handles are re-assigned through
  rule 5.
- **On "request changes":** the Manager re-plans, as it does for a decision today.

### 4. Temporary by default; "Keep" makes an agent permanent

- `Agent` gains three fields: `temporary` (bool), `workflow_id` (the workflow that created it) and
  `archived_at`.
- When that workflow completes, fails or is cancelled, its temporary agents are archived:
  - they disappear from the sidebar and the roster;
  - their messages, tasks and usage stay;
  - their handle stays reserved.
- **Keep.** The human can mark a temporary agent "Keep" at any time. ResearchOS then clears
  `temporary` and the agent becomes a normal team member.
- **Archive instead of delete.** The human can archive any agent; this also gives
  `DELETE /agents/{aid}` its meaning for agents with history. An agent with no messages, tasks or
  usage is deleted outright.

### 5. Unknown handles are never assigned silently

When a task in a plan names a handle that is neither an active agent nor an approved proposal:

1. The plan is sent back to the Manager once, naming the unknown handles. This counts against the
   workflow's call budget.
2. If it still names one, the task goes to the fallback agent as today, and ResearchOS posts a
   system message and an activity entry: "T3 was for @x, which does not exist; given to @y".

### 6. Optional automatic staffing, off by default

`limits.auto_staffing` (default `false`) is set by the human:

- When true, proposals that pass every check in section 2 are created without an approval, as
  temporary agents.
- The human is told in the team thread and in the activity log.
- The team size limit still applies.

## Consequences

- **Injection.** An injected instruction can at most make the Manager propose agents. With the
  default settings the human sees every proposal. Even when automatic staffing is on, the worst case
  is a few more temporary agents:
  - on CLIs the owner already enabled, with allowed models;
  - with no extra permissions, under the team size limit;
  - using plan limits, which plan-limit pauses already bound.
- **The Manager's view.** The Manager now reasons about the roster it has and the roster it may
  build. Its prompt grows by the list of CLIs, models and free slots.
- **Paid API mode** cannot use self-staffing. This follows the zero-additional-billing rule in
  AGENTS.md.
- **Archiving** gives every agent change a history-safe path. The roster and the sidebar must
  filter out archived agents everywhere: chat routing, plan prompts, status and the parallel-task
  scheduler.
- **Tests to add** (in `test_security.py` where they are security checks):
  - Approval and creation: no approval means no agent; a subset approval creates only the
    selected agents; automatic staffing off by default; with automatic staffing on, the team size
    limit and the other checks still apply.
  - Proposals refused: a disabled or signed-out CLI; a model outside the allowlist; a team over
    its limit; a manager role; tools, grants or a system prompt carried in a proposal; any proposal
    in paid API mode.
  - Unknown handles and archiving: an unknown handle is retried, then re-assigned with a visible
    note; temporary agents are archived when the workflow ends unless kept; archived agents are
    excluded from rosters and routing.

## Open questions

- Should a kept agent keep its workflow-specific reason as its description, or should the human
  write one?
- Should the default team for new projects shrink to the Manager alone once self-staffing works?
  The proposal is no: keep the three defaults and decide after real use.

## Implementation notes (step 9, 2026-12-06)

- Temporary agents are archived when their workflow **completes or is cancelled** (including a
  rejected final decision). A **failed** workflow keeps them, because it can be retried and its
  tasks still need their agents.
- "Request changes" on a staffing approval re-plans (a new revision), as it does for a decision.
- The checks in section 2 run twice: on the plan, and again when the human approves, so a CLI that
  was signed out or a team that filled up in the meantime still blocks creation.
- Restoring an archived temporary agent also keeps it (it becomes permanent).
