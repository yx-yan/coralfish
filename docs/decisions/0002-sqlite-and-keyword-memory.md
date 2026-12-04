# ADR 0002: SQLite as the single source of truth; keyword retrieval for memory

- Status: Accepted
- Date: 2026-12-04

## Decision

All state (projects, agents, workflows, tasks, approvals, messages, memory, activity, model calls)
lives in one SQLite database via SQLAlchemy 2. WAL mode and `foreign_keys=ON` are enabled. Shared
memory is retrieved with a simple term-overlap score in Python, ranking human-confirmed items first.
`MemoryStore.search` is the only retrieval entry point.

## Why

- Local first, zero infrastructure, trivially backed up (copy one file plus the workspace folder).
- Project memory in a research project is hundreds of items, not millions. Keyword scoring is
  predictable and easy to explain; an embedding model would add a dependency and, in Live mode, a
  data flow to a third party.

## Consequences

- One process writes the database. Running several backend workers is not supported.
- Semantic search (embeddings, `sqlite-vec` or a vector database) is on the roadmap and can replace
  `MemoryStore.search` without touching callers.
- There are no migrations yet (`create_all` only). Alembic is planned before the first schema change
  that must preserve user data.
