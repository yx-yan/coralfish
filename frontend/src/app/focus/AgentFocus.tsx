import { useProjectAttention } from "@/app/useProjectAttention";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useProjectEvents } from "@/lib/events";
import { agentLook, toneColor } from "@/lib/agentLook";
import { useAgentStatus, useAgents, useMessages, useProjects, useWorklog } from "@/lib/queries";
import type { WorkStep } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AgentMark } from "@/ui/AgentMark";
import { Button } from "@/ui/Button";
import { PencilIcon } from "@/ui/icons";
import { AgentSheet } from "../agents/AgentSheet";
import { ModelSwitcher } from "../agents/ModelSwitcher";
import { ThemeToggle } from "@/ui/ThemeToggle";
import { Drawer } from "../studio/Drawer";
import { StepDetail } from "./StepDetail";

const hm = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

const DOT: Record<WorkStep["status"], (c: string) => React.CSSProperties> = {
  done: () => ({ background: "var(--ros-muted)" }),
  live: (c) => ({ background: c, boxShadow: `0 0 0 4px color-mix(in srgb, ${c} 22%, transparent)` }),
  needs: (c) => ({ background: c, boxShadow: `0 0 0 4px color-mix(in srgb, ${c} 22%, transparent)` }),
  todo: () => ({ border: "1.5px solid var(--ros-muted)" }),
  stopped: () => ({ background: "var(--ros-line2)" }),
};

/** Level 3 (docs/redesign-v2.md): one agent's work log, each step expandable, and a thread about it. */
export function AgentFocus() {
  const { pid = "", aid = "" } = useParams();
  useProjectEvents(pid);
  useProjectAttention(pid);
  const navigate = useNavigate();
  const { data: projects } = useProjects();
  const project = projects?.find((x) => x.id === pid);
  const { data: allAgents } = useAgents(pid);
  const agents = (allAgents ?? []).filter((a) => a.enabled);
  const agent = agents.find((a) => a.id === aid);
  const { data: status } = useAgentStatus(pid);
  const { data: messages } = useMessages(pid);
  const [wid, setWid] = useState<string | null>(null);
  const { data: log } = useWorklog(pid, aid, wid);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [editing, setEditing] = useState(false);
  if (!agent)
    return <div className="p-10 text-ros-muted">{allAgents ? "This agent is not in the project." : ""}</div>;

  const look = agentLook(agent.position, agent.color);
  const color = toneColor(look.tone);
  const mine = status?.find((s) => s.id === aid);
  const steps = log?.steps ?? [];
  const done = steps.filter((s) => s.status === "done").length;
  const isOpen = (s: WorkStep) => open[s.id] ?? s.status === "needs";

  return (
    <div className="flex h-full min-h-[600px]">
      <nav
        aria-label="Agents"
        className="flex w-[68px] shrink-0 flex-col items-center gap-1.5 border-r border-ros-line bg-ros-side py-4"
      >
        <Link
          to={`/next/p/${pid}`}
          aria-label="Back to the studio"
          className="mb-2.5 flex h-11 w-11 items-center justify-center rounded-xl text-ros-muted hover:bg-ros-hover"
        >
          ←
        </Link>
        {agents.map((a) => {
          const st = status?.find((s) => s.id === a.id);
          return (
            <Link
              key={a.id}
              to={`/next/p/${pid}/a/${a.id}`}
              aria-current={a.id === aid ? "page" : undefined}
              className={cn(
                "flex h-11 w-11 items-center justify-center rounded-xl hover:bg-ros-hover",
                a.id === aid && "bg-ros-hover",
              )}
            >
              <AgentMark
                {...agentLook(a.position, a.color)}
                size={26}
                label={a.name}
                status={st?.status ?? "idle"}
              />
            </Link>
          );
        })}
        <ThemeToggle className="mt-auto h-9 w-9" />
      </nav>

      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-10 pt-12 pb-16">
          <header className="ros-in flex items-center gap-4">
            <AgentMark {...look} size={46} />
            <div className="min-w-0">
              <h1 className="font-display text-[32px] leading-tight font-medium tracking-tight">
                {agent.name}
              </h1>
              <ModelSwitcher pid={pid} agent={agent} mode={project?.mode} className="mt-1 text-ros-muted" />
            </div>
            <Button
              variant="ghost"
              size="icon"
              className="ml-auto"
              aria-label={`Edit ${agent.name}`}
              onClick={() => setEditing(true)}
            >
              <PencilIcon />
            </Button>
          </header>
          <AgentSheet
            pid={pid}
            agent={agent}
            open={editing}
            onClose={() => {
              setEditing(false);
            }}
          />

          {log?.workflow && (
            <div className="ros-in mt-7 [animation-delay:.06s]">
              <div className="flex gap-1.5" aria-hidden="true">
                {steps.map((s) => (
                  <span
                    key={s.id}
                    className="h-[5px] flex-1 rounded-full"
                    style={{
                      background:
                        s.status === "done"
                          ? color
                          : s.status === "todo"
                            ? "var(--ros-soft)"
                            : s.status === "stopped"
                              ? "var(--ros-line2)"
                              : `color-mix(in srgb, ${color} 45%, transparent)`,
                    }}
                  />
                ))}
              </div>
              <div className="mt-2.5 flex items-center gap-3 text-[13px]">
                <span className="font-medium" style={mine?.status === "needs" ? { color } : undefined}>
                  {mine?.status === "needs" ? "Needs you" : mine?.status === "working" ? "Working" : "Idle"}
                </span>
                {log.workflows.length > 1 ? (
                  <select
                    aria-label="Workflow"
                    value={log.workflow.id}
                    onChange={(e) => setWid(e.target.value)}
                    className="ml-auto max-w-[360px] truncate rounded-lg border border-ros-line bg-ros-card px-2 py-1 text-ros-muted"
                  >
                    {log.workflows.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.goal.slice(0, 70)}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className="ml-auto text-ros-muted">
                    {done} of {steps.length} steps
                  </span>
                )}
              </div>
            </div>
          )}

          {log && !log.workflow && (
            <p className="mt-12 font-display text-[17px] text-ros-muted">No work yet.</p>
          )}

          <ol className="mt-9" aria-label="Work log">
            {steps.map((s, i) => {
              const expandable = !!s.detail;
              const opened = expandable && isOpen(s);
              return (
                <li
                  key={s.id}
                  data-testid="work-step"
                  data-status={s.status}
                  className="ros-in grid grid-cols-[52px_22px_minmax(0,1fr)] gap-x-3"
                  style={{ animationDelay: `${Math.min(i, 10) * 0.04}s` }}
                >
                  <span className="pt-[15px] font-code text-xs whitespace-nowrap text-ros-muted">
                    {s.at ? hm(s.at) : ""}
                  </span>
                  <span className="flex flex-col items-center">
                    <span
                      className="mt-[17px] h-2.5 w-2.5 shrink-0 rounded-full"
                      style={DOT[s.status](color)}
                    />
                    {i < steps.length - 1 && <span className="mt-1.5 w-[1.5px] flex-1 bg-ros-line" />}
                  </span>
                  <div className="min-w-0 pb-2">
                    <button
                      type="button"
                      disabled={!expandable}
                      aria-expanded={expandable ? opened : undefined}
                      onClick={() => setOpen({ ...open, [s.id]: !opened })}
                      className={cn(
                        "-ml-3 flex w-[calc(100%+12px)] items-baseline gap-3 rounded-xl px-3 py-2.5 text-left transition-colors",
                        expandable && "hover:bg-ros-hover",
                        opened && s.status !== "needs" && "bg-ros-hover",
                        s.status === "todo" && "text-ros-muted",
                      )}
                    >
                      <span className="min-w-0 font-display text-[18px] leading-snug break-words">
                        {s.title}
                      </span>
                      {s.meta && (
                        <span className="ml-auto max-w-[40%] shrink-0 truncate text-[12.5px] text-ros-muted">
                          {s.meta}
                        </span>
                      )}
                    </button>
                    {opened && (
                      <div className="ros-in mt-1.5 mb-4 [animation-duration:.25s]">
                        <StepDetail pid={pid} step={s} />
                      </div>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        </div>
      </main>

      <Drawer
        pid={pid}
        mode={project?.mode}
        thread={aid}
        onThread={(t) => navigate(t === "team" ? `/next/p/${pid}` : `/next/p/${pid}/a/${t}`)}
        agents={agents}
        status={status}
        messages={messages}
        onShowWaiting={() => navigate(`/next/p/${pid}`)}
        openWork={false}
      />
    </div>
  );
}
