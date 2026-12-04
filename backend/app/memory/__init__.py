"""Shared project memory.

A deliberately simple store: rows in SQLite, keyword scoring in Python. `MemoryStore.search` is the
single retrieval entry point, so a vector index can replace it later without touching callers.
Every item carries a verification status so agents can tell human-confirmed facts from guesses.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MemoryItem

KINDS = ("project_context", "finding", "decision", "task_result", "open_question", "lesson")
STATUSES = ("confirmed", "agent_inferred", "unverified")
STATUS_LABEL = {
    "confirmed": "CONFIRMED BY HUMAN",
    "agent_inferred": "AGENT INFERENCE",
    "unverified": "UNVERIFIED",
}
_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = frozenset({"the", "and", "for", "with", "that", "this", "from", "are", "into", "how", "what"})


def _terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


class MemoryStore:
    def add(
        self,
        s: Session,
        project_id: str,
        *,
        kind: str,
        title: str,
        content: str,
        status: str,
        source: str,
        workflow_id: str | None = None,
        task_id: str | None = None,
    ) -> MemoryItem:
        if kind not in KINDS:
            kind = "finding"
        if status not in STATUSES:
            status = "unverified"
        item = MemoryItem(
            project_id=project_id,
            kind=kind,
            title=title[:200],
            content=content,
            status=status,
            source=source,
            workflow_id=workflow_id,
            task_id=task_id,
        )
        s.add(item)
        s.flush()
        return item

    def search(
        self, s: Session, project_id: str, query: str = "", *, kind: str | None = None, limit: int = 50
    ) -> list[MemoryItem]:
        stmt = select(MemoryItem).where(MemoryItem.project_id == project_id)
        if kind:
            stmt = stmt.where(MemoryItem.kind == kind)
        items = list(s.scalars(stmt.order_by(MemoryItem.created_at.desc())))
        terms = _terms(query)
        if not terms:
            return items[:limit]
        scored = []
        for it in items:
            hay = _terms(f"{it.title} {it.content}")
            score = len(terms & hay)
            if score:
                # Human-confirmed facts rank above guesses at equal relevance.
                scored.append((score + (0.5 if it.status == "confirmed" else 0), it))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [it for _, it in scored[:limit]]

    def context_for(self, s: Session, project_id: str, query: str, limit: int = 8) -> str:
        """Project context is always included; other memory is retrieved by relevance."""
        ctx = self.search(s, project_id, kind="project_context", limit=5)
        rel = [m for m in self.search(s, project_id, query, limit=limit + 5) if m.kind != "project_context"]
        lines = []
        for m in ctx + rel[:limit]:
            body = m.content if len(m.content) < 800 else m.content[:800] + " ..."
            lines.append(f"- [{STATUS_LABEL[m.status]}] ({m.kind}) {m.title}: {body}")
        return "\n".join(lines) if lines else "(no project memory yet)"
