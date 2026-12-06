import { Link } from "react-router";
import { agentLook, toneColor } from "@/lib/agentLook";
import type { Agent, AgentStatus } from "@/lib/types";
import { AgentMark, type MarkStatus } from "@/ui/AgentMark";
import { Button } from "@/ui/Button";
import { FolderIcon, PlusIcon, SettingsIcon } from "@/ui/icons";
import { ThemeToggle } from "@/ui/ThemeToggle";

/** The agent sidebar on a phone (docs/redesign-v2.md 7): a top strip of agent marks. A mark opens
 * that agent's thread; the status shows on the mark and in the line under its name. */
export function MobileStrip({
  projectName,
  agents,
  status,
  onThread,
  onNewAgent,
  onFiles,
  onCode,
  onSettings,
}: {
  projectName: string;
  agents: Agent[];
  status: AgentStatus[] | undefined;
  onThread: (t: string) => void;
  onNewAgent: () => void;
  onFiles: () => void;
  onCode: () => void;
  onSettings: () => void;
}) {
  const byId = Object.fromEntries((status ?? []).map((s) => [s.id, s]));
  return (
    <aside aria-label="Agents" className="shrink-0 border-b border-ros-line bg-ros-side">
      <div className="flex items-center gap-1 px-2 pt-2">
        <Link
          to="/next"
          aria-label="All projects"
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-ros-muted hover:bg-ros-hover hover:text-ros-ink"
        >
          ←
        </Link>
        <span className="min-w-0 flex-1 truncate font-display text-[19px]">{projectName}</span>
        <Button variant="ghost" size="icon" aria-label="Files" onClick={onFiles}>
          <FolderIcon size={18} />
        </Button>
        <Button variant="ghost" size="icon" aria-label="Code & runs" onClick={onCode}>
          <span className="font-code text-[13px]" aria-hidden="true">
            {"</>"}
          </span>
        </Button>
        <Button variant="ghost" size="icon" aria-label="Project settings" onClick={onSettings}>
          <SettingsIcon size={18} />
        </Button>
        <ThemeToggle />
      </div>
      <ul className="flex gap-1 overflow-x-auto px-2 pt-1 pb-2">
        {agents.map((a) => {
          const s = byId[a.id];
          const look = agentLook(a.position, a.color);
          const st: MarkStatus = s?.status ?? (a.status === "working" ? "working" : "idle");
          return (
            <li key={a.id} className="shrink-0">
              <button
                type="button"
                data-testid="agent-row"
                data-status={st}
                onClick={() => onThread(a.id)}
                className="flex w-[84px] flex-col items-center gap-1 rounded-xl px-1 py-1.5 hover:bg-ros-hover"
              >
                <AgentMark {...look} status={st} label={a.name} />
                <span className="line-clamp-2 w-full text-center text-[12px] leading-tight break-words">
                  {a.name}
                </span>
                <span
                  className="w-full truncate text-center text-[11px] leading-tight text-ros-muted"
                  style={st === "needs" ? { color: toneColor(look.tone) } : undefined}
                >
                  {st === "needs" ? "needs you" : st === "working" ? "working" : " "}
                </span>
              </button>
            </li>
          );
        })}
        <li className="shrink-0">
          <button
            type="button"
            onClick={onNewAgent}
            className="flex w-[84px] flex-col items-center gap-1 rounded-xl px-1 py-1.5 text-ros-muted hover:bg-ros-hover hover:text-ros-ink"
          >
            <span className="flex h-[30px] w-[30px] items-center justify-center rounded-full border border-dashed border-ros-line2">
              <PlusIcon size={14} />
            </span>
            <span className="text-[12px] leading-tight">New agent</span>
          </button>
        </li>
      </ul>
    </aside>
  );
}
