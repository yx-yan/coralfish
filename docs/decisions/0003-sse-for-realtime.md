# ADR 0003: Server-Sent Events for real-time updates

- Status: Accepted
- Date: 2026-12-04

## Decision

The browser receives updates over one SSE stream per project (`GET /api/projects/{id}/events`).
Commands (send message, decide, pause) are ordinary REST calls.

## Why

- Traffic is server → client: token deltas and "something changed" notifications.
- SSE works through the Vite proxy and plain HTTP, reconnects automatically and needs no extra
  library on either side.
- Events are notifications only. The database is the truth; on (re)connect the client refetches,
  so a missed event can never leave the UI in a wrong state.

## Consequences

- The event bus is in-process. A multi-process deployment would need Redis or Postgres
  `LISTEN/NOTIFY`, which is out of scope for a local tool.
