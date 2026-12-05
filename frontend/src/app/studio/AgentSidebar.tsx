import { Link } from "react-router";
import { engineLabel } from "@/components/agent";
import { agentLook, toneColor } from "@/lib/agentLook";
import type { Agent, AgentStatus, Mode } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AgentMark, type MarkStatus } from "@/ui/AgentMark";
import { BrandMark } from "@/ui/BrandMark";
import { ButtonLink } from "@/ui/Button";
import { ChevronDownIcon } from "@/ui/icons";
import { Peek } from "@/ui/Peek";
import { ThemeToggle } from "@/ui/ThemeToggle";

const ROLE: Record<Agent["role"], string> = {
  manager: "Manager",
  researcher: "Researcher",
  reviewer: "Reviewer",
  custom: "Agent",
};

const SEGMENT: Record<AgentStatus["segments"][number], (color: string) => string> = {
  done: (c) => c,
  live: (c) => `color-mix(in srgb, ${c} 40%, transparent)`,
  todo: () => "var(--ros-soft)",
  stopped: () => "var(--ros-line2)",
};

/** Level 2: what the agent does now, its tasks in the latest workflow and what it finished last. */
function AgentPeek({ a, s, mode }: { a: Agent; s: AgentStatus | undefined; mode: Mode | undefined }) {
  const color = toneColor(agentLook(a.position).tone);
  const segs = s?.segments ?? [];
  const step = segs.filter((x) => x === "done").length + (segs.includes("live") ? 1 : 0);
  return (
    <>
      <div className="flex items-baseline gap-2">
        <span className="font-medium">{a.name}</span>
        <span className="truncate text-xs text-ros-muted">{engineLabel(a, mode)}</span>
      </div>
      {segs.length > 0 && (
        <>
          <div className="mt-3 flex gap-1" aria-hidden="true">
            {segs.map((x, i) => (
              <span key={i} className="h-1 flex-1 rounded-full" style={{ background: SEGMENT[x](color) }} />
            ))}
          </div>
          <div className="mt-2 text-xs text-ros-muted">
            Step {Math.max(step, 1)} of {segs.length}
          </div>
        </>
      )}
      {s?.now && <div className="mt-2.5 font-display text-[15px] leading-snug">{s.now}</div>}
      {s?.last && <div className="mt-2 text-[12.5px] text-ros-muted">Before: {s.last.text}</div>}
    </>
  );
}

function AgentRow({
  a,
  s,
  mode,
  selected,
  onSelect,
}: {
  a: Agent;
  s: AgentStatus | undefined;
  mode: Mode | undefined;
  selected: boolean;
  onSelect: () => void;
}) {
  const look = agentLook(a.position);
  const status: MarkStatus = s?.status ?? (a.status === "working" ? "working" : "idle");
  const sub = status === "idle" ? ROLE[a.role] : (s?.now ?? (status === "working" ? "Working" : ""));
  return (
    <li>
      <Peek content={<AgentPeek a={a} s={s} mode={mode} />}>
        <button
          type="button"
          data-testid="agent-row"
          data-status={status}
          aria-pressed={selected}
          onClick={onSelect}
          className={cn(
            "flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-ros-hover",
            selected && "bg-ros-hover",
          )}
        >
          <AgentMark {...look} status={status} label={a.name} />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium">{a.name}</span>
            <span
              className={cn("block truncate text-[12.5px]", status !== "needs" && "text-ros-muted")}
              style={status === "needs" ? { color: toneColor(look.tone) } : undefined}
            >
              {sub}
            </span>
          </span>
        </button>
      </Peek>
    </li>
  );
}

export function AgentSidebar({
  pid,
  projectName,
  mode,
  agents,
  status,
  thread,
  onThread,
}: {
  pid: string;
  projectName: string;
  mode: Mode | undefined;
  agents: Agent[];
  status: AgentStatus[] | undefined;
  thread: string;
  onThread: (t: string) => void;
}) {
  const byId = Object.fromEntries((status ?? []).map((s) => [s.id, s]));
  return (
    <aside
      aria-label="Agents"
      className="flex w-[232px] shrink-0 flex-col border-r border-ros-line bg-ros-side px-3 py-4"
    >
      <Link to="/next" aria-label="All projects" className="flex items-center gap-2.5 px-2 pb-5">
        <BrandMark />
        <span className="min-w-0 flex-1 truncate font-display text-[17px]">{projectName}</span>
        <ChevronDownIcon size={14} className="shrink-0 text-ros-muted" />
      </Link>
      <ul className="flex flex-col gap-0.5">
        {agents.map((a) => (
          <AgentRow
            key={a.id}
            a={a}
            s={byId[a.id]}
            mode={mode}
            selected={thread === a.id}
            onSelect={() => onThread(thread === a.id ? "team" : a.id)}
          />
        ))}
      </ul>
      <div className="mt-auto flex items-center gap-1 px-1">
        <ButtonLink to={`/p/${pid}/chat`} variant="ghost" size="sm">
          Classic view
        </ButtonLink>
        <ThemeToggle className="ml-auto" />
      </div>
    </aside>
  );
}
