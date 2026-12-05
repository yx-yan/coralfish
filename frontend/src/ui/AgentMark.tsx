import { type AgentShape, type AgentTone, toneColor } from "@/lib/agentLook";
import { cn } from "@/lib/utils";

/** Level-1 status (docs/redesign-v2.md): working = rotating arc; needs = pulsing dot; idle = nothing. */
export type MarkStatus = "idle" | "working" | "needs";

const STATUS_TEXT: Record<MarkStatus, string> = { idle: "", working: "working", needs: "needs you" };

function Shape({ shape, color }: { shape: AgentShape; color: string }) {
  const style = { fill: color };
  switch (shape) {
    case "circle":
      return <circle cx="15" cy="15" r="8" style={style} />;
    case "triangle":
      return <path d="M15 7l8.5 15h-17z" style={style} />;
    case "half":
      return <path d="M6.5 19a8.5 8.5 0 0 1 17 0z" style={style} />;
    case "square":
      return <rect x="7.5" y="7.5" width="15" height="15" rx="3" style={style} />;
    case "diamond":
      return <path d="M15 6l9 9-9 9-9-9z" style={style} />;
  }
}

export function NeedsDot({ tone, className }: { tone: AgentTone; className?: string }) {
  return (
    <span
      aria-hidden="true"
      data-testid="needs-dot"
      className={cn("ros-pulse inline-block h-2 w-2 shrink-0 rounded-full", className)}
      style={{ background: toneColor(tone) }}
    />
  );
}

export function AgentMark({
  shape,
  tone,
  status = "idle",
  size = 30,
  label,
  className,
}: {
  shape: AgentShape;
  tone: AgentTone;
  status?: MarkStatus;
  size?: number;
  /** The agent's name. Without it the mark is decorative (the name is shown next to it). */
  label?: string;
  className?: string;
}) {
  const color = toneColor(tone);
  const text = label ? [label, STATUS_TEXT[status]].filter(Boolean).join(", ") : undefined;
  return (
    <span
      role={text ? "img" : undefined}
      aria-label={text}
      aria-hidden={text ? undefined : true}
      data-status={status}
      data-shape={shape}
      className={cn("relative inline-flex shrink-0", className)}
      style={{ width: size, height: size }}
    >
      <svg viewBox="0 0 30 30" width={size} height={size} aria-hidden="true">
        <Shape shape={shape} color={color} />
      </svg>
      {status === "working" && (
        <svg
          viewBox="0 0 30 30"
          width={size}
          height={size}
          aria-hidden="true"
          data-testid="working-ring"
          className="ros-spin absolute inset-0"
        >
          <circle
            cx="15"
            cy="15"
            r="13.5"
            style={{
              fill: "none",
              stroke: color,
              strokeWidth: 1.6,
              strokeDasharray: "22 64",
              strokeLinecap: "round",
            }}
          />
        </svg>
      )}
      {status === "needs" && <NeedsDot tone={tone} className="absolute -top-0.5 -right-0.5" />}
    </span>
  );
}
