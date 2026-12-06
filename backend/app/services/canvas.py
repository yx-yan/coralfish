"""The project canvas (ADR 0009 section 4): spatial layout in `canvas.json`, live views from DB/files."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import secrets
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from app.models import Agent, Approval, Job, Project, Task, Workflow
from app.services.projects import MARKER_DIR
from app.services.workspace import AppError, atomic_write

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.context import AppContext

log = logging.getLogger("coralfish.canvas")

FILE = "canvas.json"
LAST_GOOD = "canvas.last.json"
KINDS = ("goal", "task", "file", "paper", "note", "code", "run", "approval", "board", "sticky")
MAX_CARDS = 2000
MAX_COORD = 1_000_000
GAP = 40
CELL = 200
SIZE: dict[str, tuple[int, int]] = {
    "goal": (340, 150),
    "task": (260, 120),
    "file": (280, 170),
    "approval": (320, 180),
    "run": (280, 130),
    "board": (260, 170),
}
TEXT_PREVIEW = (".md", ".txt", ".csv", ".json", ".py", ".tex", ".yaml", ".yml", ".toml", ".pdf")
_TOOL_VERB = {"workspace.write_file": "Write", "workspace.write_note": "Write"}

_CANVAS_CACHE: dict[Path, tuple[int, int, Loaded]] = {}
_PREVIEW_CACHE: dict[Path, tuple[int, int, str]] = {}


class CanvasError(AppError):
    pass


@dataclass
class Loaded:
    canvas: dict[str, Any]
    version: str
    error: str | None = None


def empty(title: str = "Study") -> dict[str, Any]:
    return {"v": 1, "boards": {"root": {"title": title}}, "cards": {}, "edges": [], "hidden": []}


def _num(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and abs(v) <= MAX_COORD


def validate(data: Any) -> dict[str, Any]:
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
        boards[bid] = {"title": str(b.get("title", ""))[:120]} | ({"parent": b.get("parent")} if bid != "root" else {})
    for bid, b in boards.items():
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
    edges = [
        {"from": e["from"], "to": e["to"]} | ({"style": "dashed"} if e.get("style") == "dashed" else {})
        for e in (data.get("edges") if isinstance(data.get("edges"), list) else [])
        if isinstance(e, dict) and e.get("from") in cards and e.get("to") in cards
    ]
    hidden = [h[:300] for h in data.get("hidden", []) if isinstance(h, str)][:MAX_CARDS]
    return {"v": 1, "boards": boards, "cards": cards, "edges": edges, "hidden": hidden}


def _version(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


def _last_good(home: Path) -> Path:
    """Where the last valid canvas is kept: inside `.coralfish/`, which is `home` itself for an
    in-place project (ADR 0011) and a subfolder of it otherwise."""
    return home / LAST_GOOD if home.name == MARKER_DIR else home / MARKER_DIR / LAST_GOOD


def load(folder: Path, title: str = "Study", *, mutate: bool = False) -> Loaded:
    path = folder / FILE
    if path.is_symlink():
        raise CanvasError("canvas.json is a symbolic link; Coralfish will not use it.", 409)
    try:
        st = path.stat()
    except FileNotFoundError:
        return Loaded(empty(title), "none")
    cached = _CANVAS_CACHE.get(path)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        hit = cached[2]
        return Loaded(copy.deepcopy(hit.canvas), hit.version, hit.error) if mutate else hit
    raw = path.read_bytes()
    ver = _version(raw)
    try:
        res = Loaded(validate(json.loads(raw.decode("utf-8"))), ver)
    except (ValueError, CanvasError) as e:
        good = empty(title)
        last = _last_good(folder)
        if last.is_file():
            try:
                good = validate(json.loads(last.read_text(encoding="utf-8")))
            except (ValueError, CanvasError):
                pass
        res = Loaded(good, ver, error=f"canvas.json is not valid ({e}); showing the last valid canvas.")
    _CANVAS_CACHE[path] = (st.st_mtime_ns, st.st_size, res)
    return Loaded(copy.deepcopy(res.canvas), res.version, res.error) if mutate else res


def save(folder: Path, canvas: dict[str, Any]) -> str:
    text = json.dumps(canvas, indent=2) + "\n"
    raw = text.encode("utf-8")
    ver = _version(raw)
    path = folder / FILE
    atomic_write(path, text)
    atomic_write(_last_good(folder), text)
    try:
        st = path.stat()
        _CANVAS_CACHE[path] = (st.st_mtime_ns, st.st_size, Loaded(copy.deepcopy(canvas), ver))
    except OSError:
        _CANVAS_CACHE.pop(path, None)
    return ver


def replace(folder: Path, data: Any, version: str, title: str = "Study") -> str:
    current = load(folder, title)
    if current.error:
        raise CanvasError("canvas.json has an invalid hand edit; fix or delete the file first.", 409)
    if version != current.version:
        raise CanvasError("The canvas changed; reload it and try again.", 409)
    return save(folder, validate(data))


# ---- spatial grid placement (O(1) overlap lookup) ----------------------------------------------
class _SpatialIndex:
    def __init__(self, cards: dict[str, dict[str, Any]]) -> None:
        self.cells: dict[tuple[str, int, int], list[tuple[float, float, float, float]]] = {}
        self.top_col = 0
        self.anchor_hint: dict[tuple[float, float, int, int], int] = {}
        for c in cards.values():
            self.add(c["board"], c["x"], c["y"], c["w"], c["h"])

    def add(self, board: str, x: float, y: float, w: float, h: float) -> None:
        box = (x, y, x + w, y + h)
        for gx in range(math.floor(x / CELL), math.floor((x + w) / CELL) + 1):
            for gy in range(math.floor(y / CELL), math.floor((y + h) / CELL) + 1):
                self.cells.setdefault((board, gx, gy), []).append(box)

    def overlaps(self, board: str, x: float, y: float, w: float, h: float) -> bool:
        m = GAP / 2
        x0, y0, x1, y1 = x - m, y - m, x + w + m, y + h + m
        for gx in range(math.floor(x0 / CELL), math.floor(x1 / CELL) + 1):
            for gy in range(math.floor(y0 / CELL), math.floor(y1 / CELL) + 1):
                for bx0, by0, bx1, by1 in self.cells.get((board, gx, gy), ()):
                    if x < bx1 + m and x1 > bx0 and y < by1 + m and y1 > by0:
                        return True
        return False

    def place(
        self,
        total_cards: int,
        kind: str,
        near: dict[str, Any] | None,
        board: str = "root",
        size: tuple[int, int] | None = None,
    ) -> dict[str, int | float]:
        w, h = size or SIZE.get(kind, (260, 140))
        if near is None:
            start = self.top_col if board == "root" else 0
            for col in range(start, 200):
                x = 40 + col * (w + GAP)
                if not self.overlaps(board, x, 80, w, h):
                    if board == "root":
                        self.top_col = col
                    self.add(board, x, 80, w, h)
                    return {"x": x, "y": 80, "w": w, "h": h}
        else:
            top = near["y"] + near["h"] + GAP
            key = (near["x"], top, w, h)
            start_row = self.anchor_hint.get(key, 0)
            for row in range(start_row, 60):
                for col in range(12):
                    x, y = near["x"] + col * (w + GAP), top + row * (h + GAP)
                    if not self.overlaps(board, x, y, w, h):
                        self.anchor_hint[key] = row
                        self.add(board, x, y, w, h)
                        return {"x": x, "y": y, "w": w, "h": h}
        pos = {"x": 40, "y": 80 + total_cards * 20, "w": w, "h": h}
        self.add(board, pos["x"], pos["y"], w, h)
        return pos


def place(
    cards: dict[str, dict[str, Any]],
    kind: str,
    near: dict[str, Any] | None,
    board: str = "root",
    size: tuple[int, int] | None = None,
) -> dict[str, int | float]:
    return _SpatialIndex(cards).place(len(cards), kind, near, board, size)


def _written_files(raw_calls: Any) -> list[str]:
    if isinstance(raw_calls, str):
        try:
            raw_calls = json.loads(raw_calls)
        except ValueError:
            return []
    out: list[str] = []
    for call in raw_calls or []:
        if (
            isinstance(call, dict)
            and call.get("state") == "executed"
            and str(call.get("tool", "")).startswith("workspace.write")
        ):
            path = str((call.get("args") or {}).get("path", "")).strip().removeprefix("./")
            if path and path not in out:
                out.append(path)
    return out


def sync(ctx: AppContext, project_id: str) -> bool:
    """Add cards for work that has none yet. Short-circuits in memory when nothing is new."""
    with ctx.db.session() as s:
        p = s.get(Project, project_id)
        if p is None:
            return False
        folder = ctx.project_folder(p)
        if not folder.is_dir():
            return False
        folder = ctx.canvas_home(p)
        snap = load(folder, p.name)
        if snap.error:
            return False
        known = {c.get("ref") for c in snap.canvas["cards"].values() if c.get("ref")} | set(snap.canvas["hidden"])

        wfs = s.execute(
            select(Workflow.id, Workflow.report_path)
            .where(Workflow.project_id == project_id)
            .order_by(Workflow.created_at)
        ).all()
        tasks = s.execute(
            select(
                Task.id,
                Task.workflow_id,
                Task.key,
                Task.assignee_id,
                func.json_extract(Task.output_data, "$.tool_calls"),
            )
            .where(Task.project_id == project_id)
            .order_by(Task.created_at)
        ).all()
        approvals = s.execute(
            select(
                Approval.id, Approval.task_id, Approval.workflow_id, Approval.agent_id, Approval.kind, Approval.status
            )
            .where(Approval.project_id == project_id)
            .order_by(Approval.created_at)
        ).all()
        jobs = s.execute(
            select(Job.id, Job.task_id, Job.agent_id).where(Job.project_id == project_id).order_by(Job.created_at)
        ).all()

        # Fast-path check before copying canvas or building spatial grid:
        has_new = False
        for wf_id, report_path in wfs:
            if f"workflow:{wf_id}" not in known or (report_path and f"file:{report_path}" not in known):
                has_new = True
                break
        if not has_new:
            for t_id, _, _, _, raw_calls in tasks:
                if f"task:{t_id}" not in known or any(f"file:{fp}" not in known for fp in _written_files(raw_calls)):
                    has_new = True
                    break
        if not has_new:
            for a_id, _, _, _, _, status in approvals:
                if status == "pending" and f"approval:{a_id}" not in known:
                    has_new = True
                    break
        if not has_new:
            has_new = any(f"job:{j_id}" not in known for j_id, _, _ in jobs)
        if not has_new:
            return False

        canvas = copy.deepcopy(snap.canvas)
        cards, edges = canvas["cards"], canvas["edges"]
        by_ref = {c.get("ref"): cid for cid, c in cards.items() if c.get("ref")}
        skip = set(canvas["hidden"])
        grid = _SpatialIndex(cards)
        added = False

        def ensure(
            ref: str, kind: str, near_ref: str | None, author: str | None = None, size: tuple[int, int] | None = None
        ) -> None:
            nonlocal added
            if ref in skip or ref in by_ref:
                return
            near_id = by_ref.get(near_ref) if near_ref else None
            near = cards.get(near_id) if near_id else None
            board = near["board"] if near else "root"
            cid = f"c_{secrets.token_hex(5)}"
            cards[cid] = {"kind": kind, "board": board, "ref": ref} | grid.place(len(cards), kind, near, board, size)
            if author:
                cards[cid]["author"] = author
            by_ref[ref] = cid
            added = True
            if near_id:
                edges.append({"from": near_id, "to": cid})

        tasks_by_wf: dict[str | None, list[Any]] = {}
        for row in tasks:
            tasks_by_wf.setdefault(row[1], []).append(row)
        for wf_id, report_path in wfs:
            goal = f"workflow:{wf_id}"
            ensure(goal, "goal", None)
            for t_id, _, _t_key, assignee_id, raw_calls in sorted(
                tasks_by_wf.get(wf_id, ()), key=lambda r: (len(r[2]), r[2])
            ):
                ensure(f"task:{t_id}", "task", goal, assignee_id)
                for path in _written_files(raw_calls):
                    ensure(f"file:{path}", "file", f"task:{t_id}", assignee_id)
            if report_path:
                ensure(f"file:{report_path}", "file", goal)
        for a_id, task_id, wf_id, agent_id, kind, status in approvals:
            anchor = f"task:{task_id}" if task_id else (f"workflow:{wf_id}" if wf_id else None)
            if status == "pending" or f"approval:{a_id}" in by_ref:
                ensure(f"approval:{a_id}", "approval", anchor, agent_id, (340, 270) if kind == "staffing" else None)
        for j_id, task_id, agent_id in jobs:
            ensure(f"job:{j_id}", "run", f"task:{task_id}" if task_id else None, agent_id)
        if not added:
            return False
        save(folder, canvas)
    return True


def _file_preview(ws: Any, key: str) -> dict[str, Any] | None:
    try:
        path = ws.resolve(key)
        st = path.stat()
    except Exception:  # noqa: BLE001
        return None
    if not path.is_file():
        return None
    preview = ""
    if path.suffix.lower() in TEXT_PREVIEW:
        cached = _PREVIEW_CACHE.get(path)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            preview = cached[2]
        else:
            try:
                preview, _ = ws.read_text(key, max_bytes=900)
                if len(_PREVIEW_CACHE) > 4000:
                    _PREVIEW_CACHE.clear()
                _PREVIEW_CACHE[path] = (st.st_mtime_ns, st.st_size, preview)
            except Exception:  # noqa: BLE001
                preview = ""
    return {"path": key, "name": path.name, "preview": preview}


def views(ctx: AppContext, s: Session, project_id: str, canvas: dict[str, Any]) -> dict[str, dict[str, Any]]:
    cards = canvas["cards"]
    by_kind: dict[str, set[str]] = {}
    board_counts = Counter(c.get("board", "root") for c in cards.values())
    for c in cards.values():
        kind, _, key = c.get("ref", "").partition(":")
        if key:
            by_kind.setdefault(kind, set()).add(key)

    wfs = (
        {
            r.id: {"title": r.goal, "status": r.status, "phase": r.phase}
            for r in s.execute(
                select(Workflow.id, Workflow.goal, Workflow.status, Workflow.phase).where(
                    Workflow.project_id == project_id, Workflow.id.in_(by_kind["workflow"])
                )
            )
        }
        if "workflow" in by_kind
        else {}
    )
    tasks = (
        {
            r.id: {
                "key": r.key,
                "title": r.title,
                "status": r.status,
                "agent_id": r.assignee_id,
                "summary": r.summary or "",
            }
            for r in s.execute(
                select(
                    Task.id,
                    Task.key,
                    Task.title,
                    Task.status,
                    Task.assignee_id,
                    func.json_extract(Task.output_data, "$.summary").label("summary"),
                ).where(Task.project_id == project_id, Task.id.in_(by_kind["task"]))
            )
        }
        if "task" in by_kind
        else {}
    )
    approvals: dict[str, dict[str, Any]] = {}
    if "approval" in by_kind:
        for a in s.scalars(
            select(Approval).where(Approval.project_id == project_id, Approval.id.in_(by_kind["approval"]))
        ):
            v: dict[str, Any] = {
                "id": a.id,
                "title": headline(a),
                "kind": a.kind,
                "status": a.status,
                "action": a.proposed_action[:600],
                "agent_id": a.agent_id,
                "task_id": a.task_id,
            }
            if a.kind == "staffing":
                v["proposals"] = (a.payload or {}).get("proposals") or []
                v["selected"] = (a.payload or {}).get("selected")
            approvals[a.id] = v
    jobs = (
        {
            r.id: {"command": r.command, "status": r.status, "kind": r.kind, "agent_id": r.agent_id}
            for r in s.execute(
                select(Job.id, Job.command, Job.status, Job.kind, Job.agent_id).where(
                    Job.project_id == project_id, Job.id.in_(by_kind["job"])
                )
            )
        }
        if "job" in by_kind
        else {}
    )

    ws = None
    out: dict[str, dict[str, Any]] = {}
    for cid, c in cards.items():
        kind, _, key = c.get("ref", "").partition(":")
        view: dict[str, Any] | None = None
        if kind == "workflow":
            view = wfs.get(key)
        elif kind == "task":
            view = tasks.get(key)
        elif kind == "approval":
            view = approvals.get(key)
        elif kind == "job":
            view = jobs.get(key)
        elif kind == "file":
            try:
                ws = ws or ctx.workspace(project_id)
                view = _file_preview(ws, key)
            except Exception:  # noqa: BLE001
                view = None
        elif kind == "board":
            b = canvas["boards"].get(key)
            if b is not None:
                view = {"title": b["title"], "count": board_counts.get(key, 0)}
        out[cid] = view if view is not None else {"missing": True}
    return out


def headline(a: Approval) -> str:
    payload = a.payload or {}
    if a.kind == "tool" and payload.get("tool") in _TOOL_VERB:
        path = (payload.get("args") or {}).get("path")
        if isinstance(path, str) and path:
            return f"{_TOOL_VERB[payload['tool']]} {path}"
    return a.title


def focus_ref(s: Session, agent: Agent, live: Task | None, waiting: Approval | None, wf: Workflow | None) -> str | None:
    if waiting is not None:
        return f"approval:{waiting.id}"
    if live is not None:
        return f"task:{live.id}"
    if agent.role == "manager" and agent.status == "working" and wf is not None:
        return f"workflow:{wf.id}"
    return None
