import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type PointerEvent as RPointerEvent, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api, p } from "@/lib/api";
import { agentLook, toneColor } from "@/lib/agentLook";
import { useCanvas } from "@/lib/queries";
import type { Agent, AgentStatus, CanvasCard, CanvasDoc, CanvasState, ProjectFolder } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "@/ui/Button";
import { CloseIcon, FolderIcon } from "@/ui/icons";
import { CardBody } from "./cards";
import {
  boardAt,
  boardPath,
  edgePath,
  fit,
  onBoard,
  rebase,
  type View,
  withoutCard,
  zoomAt,
} from "./geometry";

type Drag = { id: string; dx: number; dy: number; moved: boolean; pointer: number } | null;
type Pan = { x: number; y: number; vx: number; vy: number; pointer: number } | null;

/** The project canvas (docs/redesign-v2.md, step 6): cards from the backend, placed in canvas.json. */
export function Canvas({
  pid,
  folder,
  agents,
  status,
  jumpTo,
  onAsk,
  onOpenFile,
  onOpenRuns,
}: {
  pid: string;
  folder: ProjectFolder | undefined;
  agents: Agent[];
  status: AgentStatus[] | undefined;
  /** A card ref to bring into view (for example the first thing that waits for the human). */
  jumpTo: { ref: string; at: number } | null;
  onAsk: (agentId: string) => void;
  onOpenFile: (path: string) => void;
  onOpenRuns: () => void;
}) {
  const { data } = useCanvas(pid);
  const qc = useQueryClient();
  const viewport = useRef<HTMLElement>(null);
  const rectRef = useRef({ left: 0, top: 0 });
  const nudgeTimer = useRef(0);
  const current = useRef<View>({ x: 0, y: 0, z: 1 }); // the view the wheel handler starts from
  const [board, setBoard] = useState("root");
  const [views, setViews] = useState<Record<string, View>>({});
  // An edit not saved yet belongs to the version it started from; a newer version replaces it.
  const [local, setLocal] = useState<{ version: string; doc: CanvasDoc } | null>(null);
  const [drag, setDrag] = useState<Drag>(null);
  const [pan, setPan] = useState<Pan>(null);
  const [box, setBox] = useState({ w: 0, h: 0 });
  const [handledJump, setHandledJump] = useState(0);
  const version = data?.version ?? "none";
  const doc = local && local.version === version ? local.doc : data?.canvas;
  const agentById = useMemo(() => Object.fromEntries(agents.map((a) => [a.id, a])), [agents]);
  const loaded = data !== undefined;

  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const syncRect = () => {
      const r = el.getBoundingClientRect();
      rectRef.current = { left: r.left, top: r.top };
      setBox({ w: el.clientWidth, h: el.clientHeight });
    };
    const ro = new ResizeObserver(syncRect);
    ro.observe(el);
    return () => {
      ro.disconnect();
      if (nudgeTimer.current) clearTimeout(nudgeTimer.current);
    };
  }, [loaded]);

  const save = useMutation({
    // The backend adds cards while agents work, so a save can be stale (409). Then the human's change is
    // replayed once onto the newest canvas instead of being dropped.
    mutationFn: async (next: CanvasDoc) => {
      const base = data?.canvas;
      try {
        const res = await api.put<{ version: string }>(p(pid, "/canvas"), { version, canvas: next });
        return { version: res.version, canvas: next, rebased: false };
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 409) || !base) throw e;
        const latest = await api.get<CanvasState>(p(pid, "/canvas"));
        const merged = rebase(base, next, latest.canvas);
        const res = await api.put<{ version: string }>(p(pid, "/canvas"), {
          version: latest.version,
          canvas: merged,
        });
        return { version: res.version, canvas: merged, rebased: true };
      }
    },
    onSuccess: ({ rebased, ...saved }) => {
      qc.setQueryData<CanvasState>(["canvas", pid, null], (old) => (old ? { ...old, ...saved } : old));
      // Cards the backend added meanwhile need their views.
      if (rebased) qc.invalidateQueries({ queryKey: ["canvas", pid] });
    },
    onError: () => {
      setLocal(null);
      qc.invalidateQueries({ queryKey: ["canvas", pid] });
    },
  });
  const edit = (next: CanvasDoc) => setLocal({ version, doc: next });
  const commit = (next: CanvasDoc) => {
    edit(next);
    save.mutate(next);
  };

  const size = () => (box.w ? box : { w: 1000, h: 800 });
  const fitted = (b: string): View =>
    doc
      ? fit(
          onBoard(doc, b).map(([, c]) => c),
          size().w,
          size().h,
        )
      : { x: 0, y: 0, z: 1 };
  // A board's view: where the human left it, or fitted to its cards until they pan or zoom.
  const v = views[board] ?? fitted(board);
  useEffect(() => {
    current.current = v;
  });

  // Bring a card into view when asked: derived state, handled once per request.
  if (jumpTo && jumpTo.at !== handledJump && doc) {
    setHandledJump(jumpTo.at);
    const hit = Object.values(doc.cards).find((c) => c.ref === jumpTo.ref);
    if (hit) {
      const { w, h } = size();
      const z = (views[hit.board] ?? fitted(hit.board)).z;
      setBoard(hit.board);
      setViews((all) => ({
        ...all,
        [hit.board]: { z, x: w / 2 - (hit.x + hit.w / 2) * z, y: h / 2 - (hit.y + hit.h / 2) * z },
      }));
    }
  }

  // Wheel: pan, or zoom with Ctrl/Cmd (and trackpad pinch).
  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      setViews((all) => {
        const cur = all[board] ?? current.current;
        if (e.ctrlKey || e.metaKey) {
          const r = el.getBoundingClientRect();
          return {
            ...all,
            [board]: zoomAt(cur, Math.exp(-e.deltaY / 300), e.clientX - r.left, e.clientY - r.top),
          };
        }
        return { ...all, [board]: { ...cur, x: cur.x - e.deltaX, y: cur.y - e.deltaY } };
      });
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [board, loaded]);

  if (!doc) return <main ref={viewport} aria-label="Canvas" className="ros-grid relative min-w-0 flex-1" />;

  const cards = onBoard(doc, board);
  const ids = new Set(cards.map(([id]) => id));
  const toCanvas = (clientX: number, clientY: number) => ({
    x: (clientX - rectRef.current.left - v.x) / v.z,
    y: (clientY - rectRef.current.top - v.y) / v.z,
  });
  const withCard = (id: string, c: CanvasCard): CanvasDoc => ({ ...doc, cards: { ...doc.cards, [id]: c } });

  const onCardDown = (e: RPointerEvent, id: string) => {
    e.stopPropagation(); // never pan from a card (and never steal a button's click)
    if (e.button !== 0 || (e.target as HTMLElement).closest("[data-nodrag], button, a")) return;
    const pt = toCanvas(e.clientX, e.clientY);
    const c = doc.cards[id];
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setDrag({ id, dx: pt.x - c.x, dy: pt.y - c.y, moved: false, pointer: e.pointerId });
  };
  const onMove = (e: RPointerEvent) => {
    if (drag && e.pointerId === drag.pointer) {
      const pt = toCanvas(e.clientX, e.clientY);
      const c = doc.cards[drag.id];
      const x = Math.round(pt.x - drag.dx);
      const y = Math.round(pt.y - drag.dy);
      if (x !== c.x || y !== c.y) {
        edit(withCard(drag.id, { ...c, x, y }));
        if (!drag.moved) setDrag({ ...drag, moved: true });
      }
    } else if (pan && e.pointerId === pan.pointer) {
      setViews((all) => ({
        ...all,
        [board]: { ...v, x: pan.vx + e.clientX - pan.x, y: pan.vy + e.clientY - pan.y },
      }));
    }
  };
  const onUp = (e: RPointerEvent) => {
    if (drag && e.pointerId === drag.pointer) {
      if (drag.moved) {
        const pt = toCanvas(e.clientX, e.clientY);
        const target = boardAt(doc, board, pt.x, pt.y, drag.id);
        const c = doc.cards[drag.id];
        commit(
          target
            ? withCard(drag.id, { ...c, board: target, x: 40, y: 80 + 20 * onBoard(doc, target).length })
            : doc,
        );
      }
      setDrag(null);
    }
    if (pan && e.pointerId === pan.pointer) setPan(null);
  };
  const onBackgroundDown = (e: RPointerEvent) => {
    if (e.button !== 0) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setPan({ x: e.clientX, y: e.clientY, vx: v.x, vy: v.y, pointer: e.pointerId });
  };
  const nudge = (id: string, dx: number, dy: number) => {
    const c = doc.cards[id];
    const next = withCard(id, { ...c, x: c.x + dx, y: c.y + dy });
    edit(next);
    if (nudgeTimer.current) clearTimeout(nudgeTimer.current);
    nudgeTimer.current = window.setTimeout(() => save.mutate(next), 200);
  };
  const addBoard = () => {
    const bid = `b_${Math.random().toString(36).slice(2, 8)}`;
    const { w, h } = size();
    commit({
      ...doc,
      boards: { ...doc.boards, [bid]: { title: "New board", parent: board } },
      cards: {
        ...doc.cards,
        [`c_${bid}`]: {
          kind: "board",
          board,
          ref: `board:${bid}`,
          x: Math.round((w / 2 - v.x) / v.z - 130),
          y: Math.round((h / 2 - v.y) / v.z - 85),
          w: 260,
          h: 170,
        },
      },
    });
  };
  const zoomBy = (f: number) => {
    const { w, h } = size();
    setViews((all) => ({ ...all, [board]: zoomAt(v, f, w / 2, h / 2) }));
  };
  const reveal = (target: "finder" | "vscode") =>
    api.post(p(pid, "/folder/reveal"), { target }).catch(() => {});

  // Honest cursors: only on the card the agent is actually working on (status.focus).
  const cursors = (status ?? []).flatMap((s) => {
    const a = agentById[s.id];
    const hit = s.focus ? cards.find(([, c]) => c.ref === s.focus) : undefined;
    return a && hit ? [{ a, card: hit[1] }] : [];
  });
  const path = boardPath(doc, board);
  const stop = (e: RPointerEvent) => e.stopPropagation();

  return (
    <main
      ref={viewport}
      aria-label="Canvas"
      data-testid="canvas"
      className={cn(
        "relative min-w-0 flex-1 touch-none overflow-hidden bg-ros-bg select-none",
        pan && "cursor-grabbing",
      )}
      style={{
        backgroundImage: "radial-gradient(var(--ros-grid) 1px, transparent 1.2px)",
        backgroundSize: `${22 * v.z}px ${22 * v.z}px`,
        backgroundPosition: `${v.x}px ${v.y}px`,
      }}
      onPointerDown={onBackgroundDown}
      onPointerMove={onMove}
      onPointerUp={onUp}
    >
      <div
        className="absolute top-0 left-0 origin-top-left"
        style={{ transform: `translate(${v.x}px, ${v.y}px) scale(${v.z})` }}
      >
        <svg
          className="pointer-events-none absolute top-0 left-0 overflow-visible"
          width="1"
          height="1"
          aria-hidden="true"
        >
          {doc.edges
            .filter((e) => ids.has(e.from) && ids.has(e.to))
            .map((e) => (
              <path
                key={`${e.from}-${e.to}`}
                d={edgePath(doc.cards[e.from], doc.cards[e.to])}
                style={{
                  fill: "none",
                  stroke: "var(--ros-line2)",
                  strokeWidth: 1.5 / Math.max(v.z, 0.5),
                  strokeDasharray: e.style === "dashed" ? "4 5" : undefined,
                }}
              />
            ))}
        </svg>
        {cards.map(([id, c], i) => {
          const cv = data?.views[id];
          const pending = c.kind === "approval" && cv?.status === "pending";
          const author = c.author ? agentById[c.author] : undefined;
          return (
            <article
              key={id}
              data-testid="canvas-card"
              data-kind={c.kind}
              data-ref={c.ref}
              tabIndex={0}
              aria-label={`${c.kind} card`}
              onPointerDown={(e) => onCardDown(e, id)}
              onKeyDown={(e) => {
                const step = e.shiftKey ? 80 : 20;
                const d: Record<string, [number, number]> = {
                  ArrowLeft: [-step, 0],
                  ArrowRight: [step, 0],
                  ArrowUp: [0, -step],
                  ArrowDown: [0, step],
                };
                if (d[e.key] && e.target === e.currentTarget) {
                  e.preventDefault();
                  nudge(id, ...d[e.key]);
                }
              }}
              className={cn(
                "group ros-in absolute top-0 left-0 rounded-[18px] bg-ros-card p-4 shadow-ros outline-none focus-visible:ring-2 focus-visible:ring-ros-line2",
                drag?.id === id ? "z-20 cursor-grabbing" : "cursor-grab",
                pending && "ros-ask",
              )}
              style={{
                translate: `${c.x}px ${c.y}px`,
                width: c.w,
                height: c.h,
                animationDelay: `${Math.min(i, 12) * 0.03}s`,
                color: pending ? toneColor(agentLook(author?.position ?? 3, author?.color).tone) : undefined,
              }}
            >
              <div className="h-full overflow-hidden text-ros-ink">
                <CardBody
                  pid={pid}
                  card={c}
                  view={cv}
                  agents={agentById}
                  onAsk={onAsk}
                  onOpenFile={onOpenFile}
                  onOpenRuns={onOpenRuns}
                  onOpenBoard={setBoard}
                />
              </div>
              <button
                type="button"
                data-nodrag
                aria-label="Remove from canvas"
                onClick={() => commit(withoutCard(doc, id))}
                className="absolute -top-2.5 -right-2.5 hidden h-7 w-7 items-center justify-center rounded-full border border-ros-line bg-ros-card text-ros-muted shadow-ros-sm group-focus-within:flex group-hover:flex hover:text-ros-ink"
              >
                <CloseIcon size={12} />
              </button>
            </article>
          );
        })}
        {cursors.map(({ a, card }) => {
          const tone = agentLook(a.position, a.color).tone;
          return (
            <div
              key={a.id}
              data-testid="agent-cursor"
              data-agent={a.handle}
              aria-hidden="true"
              className="pointer-events-none absolute top-0 left-0 z-30 flex items-start gap-0.5 transition-transform duration-700 ease-out motion-reduce:transition-none"
              style={{ transform: `translate3d(${card.x + card.w - 34}px, ${card.y - 12}px, 0)` }}
            >
              <svg viewBox="0 0 16 16" width="16" height="16">
                <path d="M1 1l13 5.5-5.5 1.8L6.8 14z" style={{ fill: toneColor(tone) }} />
              </svg>
              <span
                className="mt-3 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap"
                style={{ background: toneColor(tone), color: "var(--ros-on-agent)" }}
              >
                {a.name}
              </span>
            </div>
          );
        })}
      </div>

      <nav
        aria-label="Board path"
        className="absolute top-4 left-5 flex items-center gap-2 text-[13px] text-ros-muted"
        onPointerDown={stop}
      >
        {path.map((b, i) => (
          <span key={b} className="flex items-center gap-2">
            {i > 0 && <span aria-hidden="true">/</span>}
            {i === path.length - 1 ? (
              <span className="font-medium text-ros-ink">{doc.boards[b].title || "Study"}</span>
            ) : (
              <button type="button" className="hover:text-ros-ink" onClick={() => setBoard(b)}>
                {doc.boards[b].title || "Study"}
              </button>
            )}
          </span>
        ))}
      </nav>

      <div
        className="absolute top-3 right-4 flex items-center gap-0.5 rounded-xl bg-ros-card p-1 shadow-ros"
        onPointerDown={stop}
      >
        {folder && (
          <span
            className="max-w-[320px] truncate px-2.5 font-code text-xs text-ros-muted"
            title={folder.path}
          >
            {folder.display}
          </span>
        )}
        <Button
          variant="ghost"
          size="sm"
          aria-label="Show in Finder"
          title="Show in Finder"
          onClick={() => reveal("finder")}
        >
          <FolderIcon size={16} />
        </Button>
        <Button
          variant="ghost"
          size="sm"
          aria-label="Open in VS Code"
          title="Open in VS Code"
          onClick={() => reveal("vscode")}
        >
          <svg
            viewBox="0 0 24 24"
            width="16"
            height="16"
            aria-hidden="true"
            style={{
              fill: "none",
              stroke: "currentColor",
              strokeWidth: 1.7,
              strokeLinecap: "round",
              strokeLinejoin: "round",
            }}
          >
            <path d="M8 8l-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14" />
          </svg>
        </Button>
      </div>

      <div
        className="absolute bottom-5 left-5 flex items-center gap-0.5 rounded-xl bg-ros-card p-1 text-[13px] shadow-ros"
        onPointerDown={stop}
      >
        <Button variant="ghost" size="sm" aria-label="Zoom out" onClick={() => zoomBy(1 / 1.2)}>
          −
        </Button>
        <button
          type="button"
          className="min-w-12 text-center text-ros-muted hover:text-ros-ink"
          onClick={() => setViews((all) => ({ ...all, [board]: fitted(board) }))}
          title="Fit to screen"
        >
          {Math.round(v.z * 100)}%
        </button>
        <Button variant="ghost" size="sm" aria-label="Zoom in" onClick={() => zoomBy(1.2)}>
          +
        </Button>
        <span className="mx-1 h-5 w-px bg-ros-line" aria-hidden="true" />
        <Button variant="ghost" size="sm" onClick={addBoard}>
          Board
        </Button>
      </div>

      {data?.error && (
        <p
          role="status"
          className="absolute bottom-5 left-1/2 -translate-x-1/2 rounded-xl bg-ros-card px-4 py-2 text-[13px] text-ros-muted shadow-ros"
        >
          {data.error}
        </p>
      )}
      {cards.length === 0 && !data?.error && (
        <p className="pointer-events-none absolute inset-0 flex items-center justify-center font-display text-[17px] text-ros-muted">
          {board === "root" ? "Give the team a goal" : "Drag cards onto this board's card to add them"}
        </p>
      )}
    </main>
  );
}
