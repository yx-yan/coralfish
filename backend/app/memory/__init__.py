"""Shared project memory: SQLite rows with cached keyword scoring and verification labels."""

from __future__ import annotations

import re
from datetime import datetime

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
_TERM_CACHE: dict[str, tuple[datetime | None, frozenset[str]]] = {}


def _terms(text: str) -> frozenset[str]:
    return frozenset(w for w in _WORD.findall(text.lower()) if w not in _STOP)


def _item_terms(it: MemoryItem) -> frozenset[str]:
    cached = _TERM_CACHE.get(it.id)
    if cached is not None and cached[0] == it.updated_at:
        return cached[1]
    toks = _terms(f"{it.title} {it.content}")
    if len(_TERM_CACHE) > 20_000:
        _TERM_CACHE.clear()
    _TERM_CACHE[it.id] = (it.updated_at, toks)
    return toks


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
        item = MemoryItem(
            project_id=project_id,
            kind=kind if kind in KINDS else "finding",
            title=title[:200],
            content=content,
            status=status if status in STATUSES else "unverified",
            source=source,
            workflow_id=workflow_id,
            task_id=task_id,
        )
        s.add(item)
        s.flush()
        return item

    def search(
        self,
        s: Session,
        project_id: str,
        query: str = "",
        *,
        kind: str | None = None,
        exclude_kind: str | None = None,
        limit: int = 50,
    ) -> list[MemoryItem]:
        stmt = select(MemoryItem).where(MemoryItem.project_id == project_id).order_by(MemoryItem.created_at.desc())
        if kind:
            stmt = stmt.where(MemoryItem.kind == kind)
        if exclude_kind:
            stmt = stmt.where(MemoryItem.kind != exclude_kind)
        terms = _terms(query)
        if not terms:
            return list(s.scalars(stmt.limit(limit)))
        scored = []
        for it in s.scalars(stmt):
            score = len(terms & _item_terms(it))
            if score:
                scored.append((score + (0.5 if it.status == "confirmed" else 0), it))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [it for _, it in scored[:limit]]

    def context_for(self, s: Session, project_id: str, query: str, limit: int = 8) -> str:
        ctx = self.search(s, project_id, kind="project_context", limit=5)
        rel = self.search(s, project_id, query, exclude_kind="project_context", limit=limit)
        lines = [
            f"- [{STATUS_LABEL[m.status]}] ({m.kind}) {m.title}: "
            f"{m.content if len(m.content) < 800 else m.content[:800] + ' ...'}"
            for m in ctx + rel
        ]
        return "\n".join(lines) if lines else "(no project memory yet)"
