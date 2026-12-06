import { useEffect, useMemo, useRef, useState } from "react";
import { agentLook, toneColor } from "@/lib/agentLook";
import { useCanvas } from "@/lib/queries";
import type { Agent } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CardBody } from "./cards";
import { boardPath, onBoard } from "./geometry";

/** The canvas on a phone (docs/redesign-v2.md 7): the same cards as one vertical list in reading order
 * (top to bottom, then left to right), no pan or zoom. Boards still open in place. */
export function CardList({
  pid,
  agents,
  jumpTo,
  onAsk,
  onOpenFile,
  onOpenRuns,
}: {
  pid: string;
  agents: Agent[];
  jumpTo: { ref: string; at: number } | null;
  onAsk: (agentId: string) => void;
  onOpenFile: (path: string) => void;
  onOpenRuns: () => void;
}) {
  const { data } = useCanvas(pid);
  const [board, setBoard] = useState("root");
  const list = useRef<HTMLElement>(null);
  const agentById = useMemo(() => Object.fromEntries(agents.map((a) => [a.id, a])), [agents]);
  const doc = data?.canvas;

  // Bring the requested card into view (its board first): derived state, handled once per request.
  const [handled, setHandled] = useState(0);
  const [scrollTo, setScrollTo] = useState<{ ref: string; at: number } | null>(null);
  if (jumpTo && jumpTo.at !== handled && doc) {
    setHandled(jumpTo.at);
    const hit = Object.values(doc.cards).find((c) => c.ref === jumpTo.ref);
    if (hit) {
      setBoard(hit.board);
      setScrollTo(jumpTo);
    }
  }
  // Scroll once the card's board is shown; `scrollTo` changes only with a new request.
  useEffect(() => {
    if (!scrollTo) return;
    const el = list.current?.querySelector<HTMLElement>(`[data-ref="${CSS.escape(scrollTo.ref)}"]`);
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [scrollTo, board]);

  if (!doc) return <main aria-label="Canvas" className="min-h-0 flex-1" />;
  const cards = onBoard(doc, board).sort(([, a], [, b]) => a.y - b.y || a.x - b.x);
  const path = boardPath(doc, board);

  return (
    <main
      ref={list}
      aria-label="Canvas"
      data-testid="canvas"
      className="min-h-0 flex-1 overflow-y-auto bg-ros-bg px-4 pt-3 pb-28"
    >
      <nav aria-label="Board path" className="mb-3 flex items-center gap-2 text-[13px] text-ros-muted">
        {path.map((b, i) => (
          <span key={b} className="flex items-center gap-2">
            {i > 0 && <span aria-hidden="true">/</span>}
            {i === path.length - 1 ? (
              <span className="font-medium text-ros-ink">{doc.boards[b].title || "Study"}</span>
            ) : (
              <button type="button" className="min-h-9 hover:text-ros-ink" onClick={() => setBoard(b)}>
                {doc.boards[b].title || "Study"}
              </button>
            )}
          </span>
        ))}
      </nav>
      {cards.length === 0 && (
        <p className="mt-[30vh] text-center font-display text-[18px] text-ros-muted">Give the team a goal</p>
      )}
      <div className="flex flex-col gap-3">
        {cards.map(([id, c]) => {
          const cv = data?.views[id];
          const pending = c.kind === "approval" && cv?.status === "pending";
          const author = c.author ? agentById[c.author] : undefined;
          return (
            <article
              key={id}
              data-testid="canvas-card"
              data-kind={c.kind}
              data-ref={c.ref}
              aria-label={`${c.kind} card`}
              className={cn("ros-in rounded-[18px] bg-ros-card p-4 shadow-ros", pending && "ros-ask")}
              style={{
                // Cards keep the height they were placed with; the width follows the screen.
                height: c.h,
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
            </article>
          );
        })}
      </div>
    </main>
  );
}
