import type { CanvasCard, CanvasDoc } from "@/lib/types";

export type View = { x: number; y: number; z: number };
export const MIN_ZOOM = 0.25;
export const MAX_ZOOM = 2;
export const clampZoom = (z: number) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z));

/** Cards on one board. */
export function onBoard(doc: CanvasDoc, board: string): [string, CanvasCard][] {
  return Object.entries(doc.cards).filter(([, c]) => c.board === board);
}

/** The view that shows every card of the board, centred, never above 100%. */
export function fit(cards: CanvasCard[], width: number, height: number, pad = 64): View {
  if (!cards.length || width <= 0 || height <= 0) return { x: 0, y: 0, z: 1 };
  const minX = Math.min(...cards.map((c) => c.x));
  const minY = Math.min(...cards.map((c) => c.y));
  const maxX = Math.max(...cards.map((c) => c.x + c.w));
  const maxY = Math.max(...cards.map((c) => c.y + c.h));
  const z = clampZoom(Math.min((width - 2 * pad) / (maxX - minX), (height - 2 * pad) / (maxY - minY), 1));
  return { z, x: (width - (maxX - minX) * z) / 2 - minX * z, y: (height - (maxY - minY) * z) / 2 - minY * z };
}

/** Zoom by `factor` keeping the point (px, py) of the viewport still. */
export function zoomAt(v: View, factor: number, px: number, py: number): View {
  const z = clampZoom(v.z * factor);
  const k = z / v.z;
  return { z, x: px - (px - v.x) * k, y: py - (py - v.y) * k };
}

/** A curve from the bottom of `a` to the top of `b` (or side to side when b is level with a). */
export function edgePath(a: CanvasCard, b: CanvasCard): string {
  if (b.y >= a.y + a.h) {
    const x1 = a.x + a.w / 2,
      y1 = a.y + a.h,
      x2 = b.x + b.w / 2,
      y2 = b.y;
    const dy = Math.max(30, (y2 - y1) / 2);
    return `M${x1} ${y1} C${x1} ${y1 + dy} ${x2} ${y2 - dy} ${x2} ${y2}`;
  }
  const right = b.x >= a.x + a.w;
  const x1 = right ? a.x + a.w : a.x,
    y1 = a.y + a.h / 2;
  const x2 = right ? b.x : b.x + b.w,
    y2 = b.y + b.h / 2;
  const dx = Math.max(30, Math.abs(x2 - x1) / 2) * (right ? 1 : -1);
  return `M${x1} ${y1} C${x1 + dx} ${y1} ${x2 - dx} ${y2} ${x2} ${y2}`;
}

/** The board card under a canvas point, other than the dragged card itself. */
export function boardAt(
  doc: CanvasDoc,
  board: string,
  px: number,
  py: number,
  except: string,
): string | null {
  for (const [id, c] of onBoard(doc, board)) {
    if (id === except || c.kind !== "board" || !c.ref?.startsWith("board:")) continue;
    if (px >= c.x && px <= c.x + c.w && py >= c.y && py <= c.y + c.h) return c.ref.slice(6);
  }
  return null;
}

/** Root first, down to `board`. */
export function boardPath(doc: CanvasDoc, board: string): string[] {
  const out: string[] = [];
  let cur: string | undefined = board;
  while (cur && doc.boards[cur] && !out.includes(cur)) {
    out.unshift(cur);
    cur = doc.boards[cur].parent;
  }
  return out;
}

/** The doc without one card: its edges go too, and its ref is remembered so it does not come back. */
export function withoutCard(doc: CanvasDoc, id: string): CanvasDoc {
  const card = doc.cards[id];
  const cards = { ...doc.cards };
  delete cards[id];
  return {
    ...doc,
    cards,
    edges: doc.edges.filter((e) => e.from !== id && e.to !== id),
    hidden: card?.ref && !card.ref.startsWith("board:") ? [...doc.hidden, card.ref] : doc.hidden,
  };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const edgeKey = (e: CanvasDoc["edges"][number]) => `${e.from}>${e.to}`;

/** Replay the human's change (`base` → `mine`) onto a newer canvas (`latest`), card by card: what the
 * human added, changed or removed wins for those cards, boards and edges; everything else (cards the
 * backend placed meanwhile) is kept from `latest`. Used when a save was refused as stale. */
export function rebase(base: CanvasDoc, mine: CanvasDoc, latest: CanvasDoc): CanvasDoc {
  const merge = <T>(b: Record<string, T>, m: Record<string, T>, l: Record<string, T>) => {
    const out = { ...l };
    for (const [id, x] of Object.entries(m)) if (!same(b[id], x)) out[id] = x;
    for (const id of Object.keys(b)) if (!(id in m)) delete out[id];
    return out;
  };
  const cards = merge(base.cards, mine.cards, latest.cards);
  const baseEdges = new Set(base.edges.map(edgeKey));
  const mineEdges = new Set(mine.edges.map(edgeKey));
  const edges = [
    ...latest.edges.filter((e) => !(baseEdges.has(edgeKey(e)) && !mineEdges.has(edgeKey(e)))),
    ...mine.edges.filter((e) => !baseEdges.has(edgeKey(e))),
  ].filter(
    (e, i, all) => e.from in cards && e.to in cards && all.findIndex((x) => edgeKey(x) === edgeKey(e)) === i,
  );
  const hidden = [
    ...new Set([...latest.hidden, ...mine.hidden.filter((r) => !base.hidden.includes(r))]),
  ].filter((r) => !(base.hidden.includes(r) && !mine.hidden.includes(r)));
  return { ...latest, boards: merge(base.boards, mine.boards, latest.boards), cards, edges, hidden };
}

/** Save the human's canvas (`next`, edited from `base` at `version`). The backend adds cards while agents
 * work, so a save can be refused as stale (`isStale`, a 409). Then the change is replayed onto the newest
 * canvas; a busy workflow can move the canvas again before the replay lands, so it is retried up to
 * `replays` times rather than once, or the human's edit would be dropped. */
export async function saveWithReplay(
  io: {
    put: (version: string, canvas: CanvasDoc) => Promise<{ version: string }>;
    get: () => Promise<{ version: string; canvas: CanvasDoc }>;
    isStale: (e: unknown) => boolean;
    wait?: (ms: number) => Promise<void>;
  },
  version: string,
  base: CanvasDoc | undefined,
  next: CanvasDoc,
  replays = 5,
): Promise<{ version: string; canvas: CanvasDoc; rebased: boolean }> {
  try {
    return { version: (await io.put(version, next)).version, canvas: next, rebased: false };
  } catch (e) {
    if (!io.isStale(e) || !base) throw e;
  }
  const wait = io.wait ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  for (let attempt = 1; ; attempt++) {
    const latest = await io.get();
    const merged = rebase(base, next, latest.canvas);
    try {
      return { version: (await io.put(latest.version, merged)).version, canvas: merged, rebased: true };
    } catch (e) {
      if (!io.isStale(e) || attempt >= replays) throw e;
      await wait(50 * attempt);
    }
  }
}
