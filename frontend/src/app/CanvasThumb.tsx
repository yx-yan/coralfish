import type { ProjectOverview } from "@/lib/types";

const W = 320;
const H = 150;
const PAD = 16;

/** A miniature of the root board: the cards' boxes scaled to fit, nothing else. An empty canvas
 * shows the bare grid. */
export function CanvasThumb({ cards }: { cards: ProjectOverview["canvas"] }) {
  const minX = Math.min(...cards.map((c) => c.x));
  const minY = Math.min(...cards.map((c) => c.y));
  const maxX = Math.max(...cards.map((c) => c.x + c.w));
  const maxY = Math.max(...cards.map((c) => c.y + c.h));
  const spanX = maxX - minX || 1;
  const spanY = maxY - minY || 1;
  const scale = cards.length ? Math.min((W - 2 * PAD) / spanX, (H - 2 * PAD) / spanY, 1) : 1;
  const offX = (W - spanX * scale) / 2;
  const offY = (H - spanY * scale) / 2;
  return (
    <div
      aria-hidden="true"
      className="relative h-[150px] overflow-hidden bg-ros-bg"
      style={{
        backgroundImage: "radial-gradient(var(--ros-grid) 1px, transparent 1.2px)",
        backgroundSize: "14px 14px",
      }}
    >
      <div className="relative mx-auto h-full" style={{ width: W }}>
        {cards.map((c, i) => (
          <span
            key={i}
            className="absolute rounded-md bg-ros-card shadow-ros-sm"
            style={{
              left: offX + (c.x - minX) * scale,
              top: offY + (c.y - minY) * scale,
              width: Math.max(6, c.w * scale),
              height: Math.max(6, c.h * scale),
              boxShadow: c.kind === "approval" ? "0 0 0 2px var(--ros-agent-4)" : undefined,
            }}
          />
        ))}
      </div>
    </div>
  );
}
