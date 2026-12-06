import { Link } from "react-router";
import { ReadyDot } from "@/app/agents/engine";
import { useCliReady } from "@/app/agents/hooks";
import { engineLabel } from "@/components/agent";
import { agentLook, toneColor } from "@/lib/agentLook";
import type { Agent, AgentStatus, Mode } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AgentMark, type MarkStatus } from "@/ui/AgentMark";
import { BrandMark } from "@/ui/BrandMark";
import { Button, ButtonLink } from "@/ui/Button";
import { ChevronDownIcon, FolderIcon, PencilIcon, PlusIcon, SettingsIcon } from "@/ui/icons";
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
  const color = toneColor(agentLook(a.position, a.color).tone);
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
  onEdit,
}: {
  a: Agent;
  s: AgentStatus | undefined;
  mode: Mode | undefined;
  selected: boolean;
  onSelect: () => void;
  onEdit: () => void;
}) {
  const ready = useCliReady()[a.cli];
  // Subscription mode only: a CLI that cannot run now falls back to Manual Chat.
  const offline = mode === "subscription" && ready !== undefined && !ready.ready;
  const look = agentLook(a.position, a.color);
  const status: MarkStatus = s?.status ?? (a.status === "working" ? "working" : "idle");
  const role = a.temporary ? `${ROLE[a.role]} · temporary` : ROLE[a.role];
  const sub = status === "idle" ? role : (s?.now ?? (status === "working" ? "Working" : ""));
  return (
    <li className="group relative">
      <Peek content={<AgentPeek a={a} s={s} mode={mode} />}>
        <button
          type="button"
          data-testid="agent-row"
          data-status={status}
          data-temporary={a.temporary || undefined}
          aria-pressed={selected}
          onClick={onSelect}
          className={cn(
            "flex w-full items-center gap-3 rounded-xl py-2 pr-10 pl-2.5 text-left transition-colors hover:bg-ros-hover",
            selected && "bg-ros-hover",
          )}
        >
          <AgentMark {...look} status={status} label={a.name} />
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5">
              <span className="truncate font-medium">{a.name}</span>
              {offline && (
                <span title={ready?.reason} className="inline-flex">
                  <ReadyDot ready={false} />
                  <span className="sr-only">{ready?.reason}</span>
                </span>
              )}
            </span>
            <span
              className={cn("block truncate text-[12.5px]", status !== "needs" && "text-ros-muted")}
              style={status === "needs" ? { color: toneColor(look.tone) } : undefined}
            >
              {sub}
            </span>
          </span>
        </button>
      </Peek>
      <button
        type="button"
        aria-label={`Edit ${a.name}`}
        onClick={onEdit}
        className="absolute top-1/2 right-1 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-lg text-ros-muted opacity-0 transition-opacity group-hover:opacity-100 hover:bg-ros-soft hover:text-ros-ink focus-visible:opacity-100"
      >
        <PencilIcon size={14} />
      </button>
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
  onEdit,
  onSettings,
  onFiles,
  onCode,
}: {
  pid: string;
  projectName: string;
  mode: Mode | undefined;
  agents: Agent[];
  status: AgentStatus[] | undefined;
  thread: string;
  onThread: (t: string) => void;
  /** Open the Agent sheet: an agent, or null for a new one. */
  onEdit: (a: Agent | null) => void;
  onSettings: () => void;
  onFiles: () => void;
  onCode: () => void;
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
            onEdit={() => onEdit(a)}
          />
        ))}
      </ul>
      <button
        type="button"
        onClick={() => onEdit(null)}
        className="mt-1 flex min-h-11 items-center gap-3 rounded-xl px-2.5 text-left text-ros-muted transition-colors hover:bg-ros-hover hover:text-ros-ink"
      >
        <span className="flex h-[30px] w-[30px] items-center justify-center rounded-full border border-dashed border-ros-line2">
          <PlusIcon size={14} />
        </span>
        New agent
      </button>
      <button
        type="button"
        onClick={onFiles}
        className="flex min-h-11 items-center gap-3 rounded-xl px-2.5 text-left text-ros-muted transition-colors hover:bg-ros-hover hover:text-ros-ink"
      >
        <span className="flex h-[30px] w-[30px] items-center justify-center">
          <FolderIcon size={16} />
        </span>
        Files
      </button>
      <button
        type="button"
        onClick={onCode}
        className="flex min-h-11 items-center gap-3 rounded-xl px-2.5 text-left text-ros-muted transition-colors hover:bg-ros-hover hover:text-ros-ink"
      >
        <span
          className="flex h-[30px] w-[30px] items-center justify-center font-code text-[13px]"
          aria-hidden="true"
        >
          {"</>"}
        </span>
        Code &amp; runs
      </button>
      <div className="mt-auto flex items-center gap-1 px-1">
        <ButtonLink to={`/p/${pid}/chat`} variant="ghost" size="sm">
          Classic view
        </ButtonLink>
        <Button
          variant="ghost"
          size="icon"
          className="ml-auto"
          aria-label="Project settings"
          onClick={onSettings}
        >
          <SettingsIcon size={18} />
        </Button>
        <ThemeToggle />
      </div>
    </aside>
  );
}
