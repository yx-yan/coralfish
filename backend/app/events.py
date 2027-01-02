"""In-process pub/sub that fans events out to SSE subscribers of one project.

Events are notifications only: the database stays the source of truth, so a client that misses
events (reconnect, restart) just refetches.
"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any

RESYNC = json.dumps({"type": "resync", "data": {}})


class EventBus:
    def __init__(self, queue_size: int = 1000):
        self._subs: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._queue_size = queue_size

    def subscribe(self, project_id: str) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(self._queue_size)
        self._subs[project_id].add(q)
        return q

    def unsubscribe(self, project_id: str, q: asyncio.Queue[str]) -> None:
        self._subs[project_id].discard(q)

    def publish(self, project_id: str, type_: str, data: dict[str, Any] | None = None) -> None:
        payload = json.dumps({"type": type_, "data": data or {}}, default=str)
        for q in list(self._subs.get(project_id, ())):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                # A stalled client must not block agents. Replace what it missed with one event that
                # makes it refetch everything.
                while not q.empty():
                    q.get_nowait()
                q.put_nowait(RESYNC)
