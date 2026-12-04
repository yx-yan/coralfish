# ADR 0001: A persisted state machine instead of LangGraph

- Status: Accepted
- Date: 2026-12-04

## Context

The brief suggests LangGraph for orchestration. The MVP's hard requirements are narrow and strict:
structured tasks as database rows, a pause on any gated action that survives a server restart, a
human decision that resumes, revises or closes the workflow, explicit execution limits, and tests
that prove all of this without a model.

## Decision

Orchestration is a small explicit state machine (`backend/app/orchestration/engine.py`), persisted in
the same SQLite database as everything else:

`planning → executing → reviewing → synthesizing → awaiting_decision → reporting → done`

Each step loads its state from the database, performs one unit of work (usually one model call) and
commits the result before the next step starts. "Waiting for a human" is a row state
(`workflow.status = waiting_approval`), not a suspended coroutine or a graph checkpoint.

## Why not LangGraph for v0.1

- The workflow shape is fixed and known. LangGraph's strength is flexible graphs; we need a handful
  of transitions that are easy to read and test.
- One store of truth. With LangGraph checkpoints we would keep graph state in a checkpointer *and*
  tasks/approvals in our own tables, and have to keep them consistent across restarts.
- Approval is a domain object with its own lifecycle (pending → approved / rejected /
  changes_requested / cancelled). Modelling it as our own row makes backend enforcement direct.
- Fewer moving parts and dependencies for a local-first tool; the whole engine is one readable module (about 1,300 lines including chat routing).

## Consequences

- Adding a new kind of workflow means adding phases and handlers in Python, not drawing a graph.
- Parallel task execution is not implemented yet (tasks run one at a time in dependency order).
- If workflows become user-defined graphs, revisit: LangGraph (with a SQLite checkpointer) or a
  similar engine could sit behind the same `Engine` API.
