# ADR 0012: Autopilot: a completion check re-plans by itself until the goal is done

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Builds on: [ADR 0005](0005-structured-output-and-backend-gating.md) (agents propose, the backend
  decides), the automatic rework rounds of the review phase

## Context

A workflow runs plan → tasks → review (with automatic rework) → proposal, then stops for the human.
When the result falls short of the goal, the human has to read it, write "request changes" and wait
for the next revision, possibly several times. The owner wants to hand over a goal and let the team
keep going until it is done, without being asked after every revision.

Two things were missing: nothing decided whether the *goal* (not a single task) was met, and nothing
started a new revision without the human.

## Decision

1. **Completion criteria.** A goal may carry `done_when`, free text saying what "done" means (for
   example "the test suite passes and the report gives the ablation result"). It is stored on the
   workflow, shown to the Manager when planning, and checked after each review. Without it, the check
   uses the goal and the tasks' acceptance criteria.
2. **A `judging` phase** between review and synthesis, only when `limits.autopilot_rounds > 0`
   (default 0: off; set per project). One agent judges `{"done", "gaps", "progress"}` from the task
   outputs, the open review issues and the platform's own records (code, tests, experiment runs; agent
   claims about runs do not count). The judge is the agent most independent of the work: a CLI that
   wrote the fewest tasks, then not an author, then a reviewer, then not the manager.
3. **Automatic re-plan.** When the check fails, the engine starts the next revision itself: the gaps
   become the planning feedback, `workflows.autopilot_round` counts the rounds, and the work is
   planned, executed and reviewed again as for a human "request changes".
4. **The backend decides when to stop**, never the prompt. Autopilot hands over to the proposal and the
   human when:
   - the check passes;
   - the check names no gap to work on;
   - a round made no progress: the judge says so, or it lists the same gaps as the previous check;
   - `autopilot_rounds` rounds were used.
   The usual budgets (calls, tokens, cost, time) still pause the workflow. Autopilot re-plans do not
   count against `max_revisions`, which stays the limit for the human's own requests.
5. **Nothing else becomes automatic.** Gated tool calls, permission grants beyond the ceiling,
   experiment runs and staffing still wait for the human, and the final decision is always the
   human's. The recommendation says what the last check found.

## Consequences

- A goal can now run through several revisions unattended, which spends more of the owner's plan
  limits. That is why it is off by default and bounded twice (rounds and the stall check).
- The judge is a model and can be wrong in both directions; a passed check only skips further
  rounds, it approves nothing. Objective evidence (tests run by Coralfish) is in its prompt.
- Starting a new revision now resets `review_round` (also on a human "request changes"); before this
  change a revision after automatic rework skipped review of its new tasks.
