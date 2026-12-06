import { describe, expect, it } from "vitest";
import type { CanvasDoc } from "@/lib/types";
import { boardAt, boardPath, edgePath, fit, rebase, withoutCard, zoomAt } from "./geometry";

const card = (x: number, y: number, w = 100, h = 50, extra = {}) => ({
  kind: "task" as const,
  board: "root",
  x,
  y,
  w,
  h,
  ...extra,
});
const doc: CanvasDoc = {
  v: 1,
  boards: {
    root: { title: "Study" },
    b1: { title: "Data", parent: "root" },
    b2: { title: "Raw", parent: "b1" },
  },
  cards: {
    a: card(0, 0, 100, 50, { ref: "task:t1" }),
    b: card(0, 200, 100, 50),
    bd: { kind: "board", board: "root", x: 300, y: 0, w: 200, h: 100, ref: "board:b1" },
  },
  edges: [{ from: "a", to: "b" }],
  hidden: [],
};

describe("canvas geometry", () => {
  it("fits cards centred without zooming past 100%", () => {
    const v = fit([doc.cards.a, doc.cards.b], 1000, 800);
    expect(v.z).toBe(1);
    expect(v.x).toBe((1000 - 100) / 2);
    const small = fit([card(0, 0, 4000, 100)], 1000, 800);
    expect(small.z).toBeLessThan(1);
    expect(fit([], 1000, 800)).toEqual({ x: 0, y: 0, z: 1 });
  });

  it("zooms around a fixed point", () => {
    const v = zoomAt({ x: 0, y: 0, z: 1 }, 2, 100, 100);
    expect(v).toEqual({ x: -100, y: -100, z: 2 });
    expect(zoomAt({ x: 0, y: 0, z: 2 }, 4, 0, 0).z).toBe(2);
  });

  it("draws edges downwards or sideways", () => {
    expect(edgePath(doc.cards.a, doc.cards.b)).toMatch(/^M50 50 C/);
    expect(edgePath(doc.cards.a, card(300, 0))).toMatch(/^M100 25 C/);
  });

  it("finds a board under a point and the path of boards", () => {
    expect(boardAt(doc, "root", 350, 50, "a")).toBe("b1");
    expect(boardAt(doc, "root", 350, 50, "bd")).toBeNull();
    expect(boardAt(doc, "root", 10, 10, "b")).toBeNull();
    expect(boardPath(doc, "b2")).toEqual(["root", "b1", "b2"]);
  });

  it("removes a card with its edges and remembers its ref", () => {
    const next = withoutCard(doc, "a");
    expect(next.cards.a).toBeUndefined();
    expect(next.edges).toEqual([]);
    expect(next.hidden).toEqual(["task:t1"]);
    expect(withoutCard(doc, "bd").hidden).toEqual([]);
  });
});

describe("rebase", () => {
  const doc = (cards: CanvasDoc["cards"], extra: Partial<CanvasDoc> = {}): CanvasDoc => ({
    v: 1,
    boards: { root: { title: "Study" } },
    cards,
    edges: [],
    hidden: [],
    ...extra,
  });

  it("replays the human's change onto cards the backend added meanwhile", () => {
    const base = doc(
      { a: card(0, 0, 100, 50, { ref: "task:a" }), b: card(200, 0, 100, 50, { ref: "task:b" }) },
      { edges: [{ from: "a", to: "b" }] },
    );
    const mine = { ...withoutCard(base, "b"), cards: { a: card(50, 60, 100, 50, { ref: "task:a" }) } };
    const latest = doc(
      { ...base.cards, c: card(0, 300, 100, 50, { ref: "file:x" }) },
      {
        edges: [
          { from: "a", to: "b" },
          { from: "a", to: "c" },
        ],
      },
    );
    const out = rebase(base, mine, latest);
    expect(Object.keys(out.cards).sort()).toEqual(["a", "c"]);
    expect(out.cards.a.x).toBe(50); // the human's move
    expect(out.edges).toEqual([{ from: "a", to: "c" }]); // the edge to the removed card is gone
    expect(out.hidden).toEqual(["task:b"]);
  });

  it("keeps the backend's version of cards the human did not touch", () => {
    const base = doc({ a: card(0, 0), b: card(10, 10) });
    const mine = doc({ a: card(5, 5), b: card(10, 10) });
    const latest = doc({ a: card(0, 0), b: card(10, 10, 300, 200) });
    const out = rebase(base, mine, latest);
    expect(out.cards.a.x).toBe(5);
    expect(out.cards.b.w).toBe(300);
  });
});
