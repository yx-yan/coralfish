import { Link } from "react-router";
import { useAgentMap, useProject } from "@/lib/project";
import { useActivity, useAgents, useApprovals, useTasks } from "@/lib/queries";
import { timeAgo } from "@/lib/utils";
import { AgentAvatar, PROVIDER_LABEL } from "./agent";
import { TaskStatusBadge } from "./status";
import { Empty } from "./ui/page";

function Block({ title, children, to }: { title: string; children: React.ReactNode; to?: string }) {
  return (
    <section className="border-b border-zinc-200 py-3 dark:border-zinc-800">
      <div className="flex items-center justify-between px-4 pb-1.5">
        <h2 className="text-[11px] font-semibold tracking-wide text-zinc-500 uppercase">{title}</h2>
        {to && (
          <Link to={to} className="text-[11px] text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100">
            View all
          </Link>
        )}
      </div>
      {children}
    </section>
  );
}

export function RightRail({ pid }: { pid: string }) {
  const { data: agents } = useAgents(pid);
  const { data: tasks } = useTasks(pid);
  const { data: approvals } = useApprovals(pid);
  const { data: activity } = useActivity(pid);
  const byId = useAgentMap(pid);
  const mock = useProject()?.mode === "mock";
  const active = (tasks ?? []).filter((t) =>
    ["in_progress", "waiting_approval", "pending", "blocked"].includes(t.status),
  );
  const pending = (approvals ?? []).filter((a) => a.status === "pending");

  return (
    <aside
      className="hidden w-72 shrink-0 overflow-y-auto border-l border-zinc-200 xl:block dark:border-zinc-800"
      aria-label="Project status"
    >
      <Block title="Agents" to={`/p/${pid}/agents`}>
        <ul className="space-y-1 px-4">
          {agents?.map((a) => (
            <li key={a.id} className="flex items-center gap-2.5 py-1" data-testid="agent-status">
              <AgentAvatar agent={a} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{a.name}</div>
                <div className="truncate text-[11px] text-zinc-500">
                  {mock ? "Simulated · " : ""}
                  {PROVIDER_LABEL[a.provider] ?? a.provider} · {a.model}
                </div>
              </div>
              <span
                className={
                  a.status === "working"
                    ? "text-[11px] font-medium text-emerald-600"
                    : "text-[11px] text-zinc-400"
                }
              >
                {a.enabled ? (a.status === "working" ? "Working" : "Idle") : "Disabled"}
              </span>
            </li>
          ))}
        </ul>
      </Block>
      <Block title={`Active tasks (${active.length})`} to={`/p/${pid}/tasks`}>
        {active.length === 0 ? (
          <Empty>No active tasks.</Empty>
        ) : (
          <ul className="space-y-1.5 px-4">
            {active.map((t) => (
              <li key={t.id} className="text-sm">
                <div className="flex items-center gap-1.5">
                  <AgentAvatar agent={t.assignee_id ? byId[t.assignee_id] : null} size="sm" />
                  <span className="font-mono text-[11px] text-zinc-500">{t.key}</span>
                  <span className="truncate">{t.title}</span>
                </div>
                <div className="mt-0.5 pl-6">
                  <TaskStatusBadge status={t.status} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </Block>
      <Block title={`Approvals (${pending.length})`} to={`/p/${pid}/approvals`}>
        {pending.length === 0 ? (
          <Empty>Nothing waiting for you.</Empty>
        ) : (
          <ul className="space-y-1 px-4">
            {pending.map((a) => (
              <li key={a.id}>
                <Link
                  to={`/p/${pid}/approvals`}
                  className="block rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs hover:bg-amber-100 dark:border-amber-500/30 dark:bg-amber-500/10"
                >
                  <div className="font-medium text-amber-900 dark:text-amber-200">{a.title}</div>
                  <div className="text-amber-700 dark:text-amber-400">
                    {a.kind === "tool" ? "Gated action" : "Research decision"} · review now
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Block>
      <Block title="Activity" to={`/p/${pid}/activity`}>
        <ul className="space-y-1.5 px-4">
          {(activity ?? []).slice(0, 12).map((e) => (
            <li key={e.id} className="text-xs leading-snug">
              <span className="font-medium text-zinc-700 dark:text-zinc-300">
                {e.actor === "human" ? "You" : e.actor === "system" ? "System" : "@" + e.actor}
              </span>{" "}
              <span className="text-zinc-500">{e.summary}</span>
              <div className="text-[10px] text-zinc-400">{timeAgo(e.created_at)}</div>
            </li>
          ))}
        </ul>
      </Block>
    </aside>
  );
}
