"""The project canvas (ADR 0009 section 4).

`canvas.json` in the project folder holds layout only: boards, cards (position, size, board, kind,
the agent that produced them) and edges. Each card points with `ref` at a database row or a project
file; what a card shows always comes from that row or file.

- The backend adds cards when work produces something (`sync`): a workflow's goal, its tasks, files
  agents wrote, its report, approvals and experiment runs. They are placed in a free slot near the
  related card. Cards the human removed are listed in `hidden` and never come back.
- The human moves cards and boards through `replace` with the version they last read.
- Agents never write the layout: no tool reaches this module, and `Workspace` refuses `canvas.json`.
- Writes are atomic. The last valid canvas is kept in `.coralfish/canvas.last.json`; while a hand
  edit leaves `canvas.json` invalid, readers get that copy and nothing overwrites the file.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.models import Agent, Approval, Job, Project, Task, Workflow
from app.services.projects import LEGACY_MARKER_DIR, MARKER_DIR, adopt_marker_dir

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.context import AppContext

log = logging.getLogger("coralfish.canvas")

FILE = "canvas.json"
LAST_GOOD = f"{MARKER_DIR}/canvas.last.json"
# Legacy last-good canvas path before the rename to Coralfish.
LEGACY_LAST_GOOD = f"{LEGACY_MARKER_DIR}/canvas.last.json"
KINDS = ("goal", "task", "file", "paper", "note", "code", "run", "approval", "board", "sticky")
MAX_CARDS = 2000
MAX_COORD = 1_000_000
GAP = 40
SIZE: dict[str, tuple[int, int]] = {
    "goal": (340, 150),
    "task": (260, 120),
    "file": (280, 170),
    "approval": (320, 180),
    "run": (280, 130),
    "board": (260, 170),
}
TEXT_PREVIEW = (".md", ".txt", ".csv", ".json", ".py", ".tex", ".yaml", ".yml", ".toml")


class CanvasError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Loaded:
    canvas: dict[str, Any]
    version: str
    error: str | None = None  # canvas.json is invalid; `canvas` is the last valid copy


def empty(title: str = "Study") -> dict[str, Any]:
    return {"v": 1, "boards": {"root": {"title": title}}, "cards": {}, "edges": [], "hidden": []}


# ---- validation -------------------------------------------------------------------------------
def _num(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and abs(v) <= MAX_COORD


def validate(data: Any) -> dict[str, Any]:
    """A well-formed canvas, or CanvasError. Unknown keys are dropped."""
    if not isinstance(data, dict) or data.get("v") != 1:
        raise CanvasError("Not a version 1 canvas.")
    boards_in, cards_in = data.get("boards"), data.get("cards")
    if not isinstance(boards_in, dict) or "root" not in boards_in or not isinstance(cards_in, dict):
        raise CanvasError("A canvas needs boards (with root) and cards.")
    if len(cards_in) > MAX_CARDS or len(boards_in) > MAX_CARDS:
        raise CanvasError("Too many cards.")
    boards: dict[str, dict[str, Any]] = {}
    for bid, b in boards_in.items():
        if not isinstance(bid, str) or not isinstance(b, dict) or len(bid) > 60:
            raise CanvasError("Invalid board.")
        title = str(b.get("title", ""))[:120]
        parent = b.get("parent")
        boards[bid] = {"title": title} | ({"parent": parent} if bid != "root" else {})
    for bid, b in boards.items():  # parents exist and there is no cycle
        seen, cur = {bid}, b.get("parent")
        while cur is not None:
            if cur not in boards or cur in seen:
                raise CanvasError(f"Board {bid} has an invalid parent.")
            seen.add(cur)
            cur = boards[cur].get("parent")
        if bid != "root" and b.get("parent") is None:
            raise CanvasError(f"Board {bid} needs a parent.")
    cards: dict[str, dict[str, Any]] = {}
    for cid, c in cards_in.items():
        if not isinstance(cid, str) or len(cid) > 60 or not isinstance(c, dict):
            raise CanvasError("Invalid card.")
        if c.get("kind") not in KINDS or c.get("board", "root") not in boards:
            raise CanvasError(f"Card {cid} has an unknown kind or board.")
        if not all(_num(c.get(k)) for k in ("x", "y", "w", "h")) or c["w"] <= 0 or c["h"] <= 0:
            raise CanvasError(f"Card {cid} has an invalid position or size.")
        card = {k: c[k] for k in ("kind", "x", "y", "w", "h")} | {"board": c.get("board", "root")}
        for k in ("ref", "author"):
            if isinstance(c.get(k), str) and c[k]:
                card[k] = c[k][:300]
        cards[cid] = card
    edges = []
    for e in data.get("edges", []) if isinstance(data.get("edges"), list) else []:
        if isinstance(e, dict) and e.get("from") in cards and e.get("to") in cards:
            edges.append(
                {"from": e["from"], "to": e["to"]} | ({"style": "dashed"} if e.get("style") == "dashed" else {})
            )
    hidden = [h[:300] for h in data.get("hidden", []) if isinstance(h, str)][:MAX_CARDS]
    return {"v": 1, "boards": boards, "cards": cards, "edges": edges, "hidden": hidden}


# ---- reading and writing ----------------------------------------------------------------------
def _version(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


def _atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load(folder: Path, title: str = "Study") -> Loaded:
    adopt_marker_dir(folder)
    path = folder / FILE
    if path.is_symlink():
        raise CanvasError("canvas.json is a symbolic link; Coralfish will not use it.", 409)
    if not path.exists():
        return Loaded(empty(title), "none")
    raw = path.read_bytes()
    try:
        return Loaded(validate(json.loads(raw.decode("utf-8"))), _version(raw))
    except (ValueError, CanvasError) as e:
        good = empty(title)
        for rel in (LAST_GOOD, LEGACY_LAST_GOOD):
            last = folder / rel
            if not last.is_file():
                continue
            try:
                good = validate(json.loads(last.read_text(encoding="utf-8")))
                break
            except (ValueError, CanvasError):
                continue
        return Loaded(good, _version(raw), error=f"canvas.json is not valid ({e}); showing the last valid canvas.")


def save(folder: Path, canvas: dict[str, Any]) -> str:
    adopt_marker_dir(folder)
    text = json.dumps(canvas, indent=2) + "\n"
    _atomic(folder / FILE, text)
    _atomic(folder / LAST_GOOD, text)
    return _version(text.encode("utf-8"))


def replace(folder: Path, data: Any, version: str, title: str = "Study") -> str:
    """The human's whole-canvas update: refused when stale or while the file is invalid."""
    current = load(folder, title)
    if current.error:
        raise CanvasError("canvas.json has an invalid hand edit; fix or delete the file first.", 409)
    if version != current.version:
        raise CanvasError("The canvas changed; reload it and try again.", 409)
    return save(folder, validate(data))


# ---- placement --------------------------------------------------------------------------------
def _overlaps(cards: dict[str, dict[str, Any]], board: str, x: float, y: float, w: float, h: float) -> bool:
    m = GAP / 2
    for c in cards.values():
        if c["board"] != board:
            continue
        if x < c["x"] + c["w"] + m and x + w + m > c["x"] and y < c["y"] + c["h"] + m and y + h + m > c["y"]:
            return True
    return False


def place(
    cards: dict[str, dict[str, Any]],
    kind: str,
    near: dict[str, Any] | None,
    board: str = "root",
    size: tuple[int, int] | None = None,
) -> dict:
    """A free slot for a new card: below `near` and then to its right, or for a card with no anchor
    the first free column along the top."""
    w, h = size or SIZE.get(kind, (260, 140))
    if near is None:
        for col in range(200):
            x = 40 + col * (w + GAP)
            if not _overlaps(cards, board, x, 80, w, h):
                return {"x": x, "y": 80, "w": w, "h": h}
    else:
        top = near["y"] + near["h"] + GAP
        for row in range(60):
            for col in range(12):
                x, y = near["x"] + col * (w + GAP), top + row * (h + GAP)
                if not _overlaps(cards, board, x, y, w, h):
                    return {"x": x, "y": y, "w": w, "h": h}
    return {"x": 40, "y": 80 + len(cards) * 20, "w": w, "h": h}


def _written_files(task: Task) -> list[str]:
    out = []
    for call in (task.output_data or {}).get("tool_calls", []) or []:
        if call.get("state") == "executed" and str(call.get("tool", "")).startswith("workspace.write"):
            path = str((call.get("args") or {}).get("path", "")).strip().removeprefix("./")
            if path and path not in out:
                out.append(path)
    return out


def sync(ctx: AppContext, project_id: str) -> bool:
    """Add cards for work that has none yet. Returns whether the canvas changed."""
    with ctx.db.session() as s:
        p = s.get(Project, project_id)
        if p is None:
            return False
        folder = ctx.project_folder(p)
        if not folder.is_dir():
            return False
        state = load(folder, p.name)
        if state.error:
            return False  # never overwrite a hand edit that does not parse
        canvas = state.canvas
        cards, edges = canvas["cards"], canvas["edges"]
        by_ref = {c.get("ref"): cid for cid, c in cards.items() if c.get("ref")}
        skip = set(canvas["hidden"])
        added = False

        def ensure(
            ref: str, kind: str, near_ref: str | None, author: str | None = None, size: tuple[int, int] | None = None
        ) -> None:
            nonlocal added
            if ref in skip:
                return
            near_id = by_ref.get(near_ref) if near_ref else None
            if ref not in by_ref:
                near = cards.get(near_id) if near_id else None
                board = near["board"] if near else "root"
                cid = f"c_{secrets.token_hex(5)}"
                cards[cid] = {"kind": kind, "board": board, "ref": ref} | place(cards, kind, near, board, size)
                if author:
                    cards[cid]["author"] = author
                by_ref[ref] = cid
                added = True
                if near_id:
                    edges.append({"from": near_id, "to": cid})

        wfs = list(s.scalars(select(Workflow).where(Workflow.project_id == project_id).order_by(Workflow.created_at)))
        tasks = list(s.scalars(select(Task).where(Task.project_id == project_id).order_by(Task.created_at)))
        approvals = list(
            s.scalars(select(Approval).where(Approval.project_id == project_id).order_by(Approval.created_at))
        )
        jobs = list(s.scalars(select(Job).where(Job.project_id == project_id).order_by(Job.created_at)))
        for wf in wfs:
            goal = f"workflow:{wf.id}"
            ensure(goal, "goal", None)
            for t in sorted((t for t in tasks if t.workflow_id == wf.id), key=lambda t: (len(t.key), t.key)):
                ensure(f"task:{t.id}", "task", goal, t.assignee_id)
                for path in _written_files(t):
                    ensure(f"file:{path}", "file", f"task:{t.id}", t.assignee_id)
            if wf.report_path:
                ensure(f"file:{wf.report_path}", "file", goal)
        for a in approvals:
            anchor = f"task:{a.task_id}" if a.task_id else (f"workflow:{a.workflow_id}" if a.workflow_id else None)
            if a.status == "pending" or f"approval:{a.id}" in by_ref:
                # A staffing request lists the proposed agents, so its card is taller.
                ensure(f"approval:{a.id}", "approval", anchor, a.agent_id, (340, 270) if a.kind == "staffing" else None)
        for j in jobs:
            ensure(f"job:{j.id}", "run", f"task:{j.task_id}" if j.task_id else None, j.agent_id)
        if not added:
            return False
        save(folder, canvas)
    return True


# ---- what a card shows ------------------------------------------------------------------------
def views(ctx: AppContext, s: Session, project_id: str, canvas: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The content behind each card's ref, read from the database or the project folder now. A ref
    that no longer resolves is {"missing": True}; nothing is invented."""
    out: dict[str, dict[str, Any]] = {}
    ws = None
    for cid, c in canvas["cards"].items():
        ref = c.get("ref", "")
        kind, _, key = ref.partition(":")
        view: dict[str, Any] | None = None
        if kind == "workflow":
            wf = s.get(Workflow, key)
            if wf and wf.project_id == project_id:
                view = {"title": wf.goal, "status": wf.status, "phase": wf.phase}
        elif kind == "task":
            t = s.get(Task, key)
            if t and t.project_id == project_id:
                view = {
                    "key": t.key,
                    "title": t.title,
                    "status": t.status,
                    "agent_id": t.assignee_id,
                    "summary": (t.output_data or {}).get("summary") or "",
                }
        elif kind == "approval":
            a = s.get(Approval, key)
            if a and a.project_id == project_id:
                view = {
                    "id": a.id,
                    "title": headline(a),
                    "kind": a.kind,
                    "status": a.status,
                    "action": a.proposed_action[:600],
                    "agent_id": a.agent_id,
                    "task_id": a.task_id,
                }
                if a.kind == "staffing":
                    view["proposals"] = (a.payload or {}).get("proposals") or []
                    view["selected"] = (a.payload or {}).get("selected")
        elif kind == "job":
            j = s.get(Job, key)
            if j and j.project_id == project_id:
                view = {"command": j.command, "status": j.status, "kind": j.kind, "agent_id": j.agent_id}
        elif kind == "file":
            try:
                ws = ws or ctx.workspace(project_id)
                path = ws.resolve(key)
                if path.is_file():
                    preview = ""
                    if path.suffix.lower() in TEXT_PREVIEW:
                        preview, _ = ws.read_text(key, max_bytes=900)
                    view = {"path": key, "name": path.name, "preview": preview}
            except Exception:  # noqa: BLE001 - a bad path or a missing folder shows as missing
                view = None
        elif kind == "board":
            b = canvas["boards"].get(key)
            if b is not None:
                inside = sum(1 for x in canvas["cards"].values() if x["board"] == key)
                view = {"title": b["title"], "count": inside}
        out[cid] = view if view is not None else {"missing": True}
    return out


_TOOL_VERB = {"workspace.write_file": "Write", "workspace.write_note": "Write"}


def headline(a: Approval) -> str:
    """A short, plain title: "Write documents/x.md" rather than the raw tool call."""
    payload = a.payload or {}
    if a.kind == "tool" and payload.get("tool") in _TOOL_VERB:
        path = (payload.get("args") or {}).get("path")
        if isinstance(path, str) and path:
            return f"{_TOOL_VERB[payload['tool']]} {path}"
    return a.title


def focus_ref(s: Session, agent: Agent, live: Task | None, waiting: Approval | None, wf: Workflow | None) -> str | None:
    """The card an agent is working on, for its cursor: what waits for the human, its live task, or the
    manager's running workflow. None when idle."""
    if waiting is not None:
        return f"approval:{waiting.id}"
    if live is not None:
        return f"task:{live.id}"
    if agent.role == "manager" and agent.status == "working" and wf is not None:
        return f"workflow:{wf.id}"
    return None
