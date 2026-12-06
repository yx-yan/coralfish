import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/lib/api";
import { AgentAvatar, engineLabel } from "@/components/agent";
import { PlanUsage } from "@/components/PlanUsage";
import { TASK_COLUMNS, WorkflowStatusBadge } from "@/components/status";
import { Empty, PageHeader, Section } from "@/components/ui/page";
import { usePid, useProject } from "@/lib/project";
import { useActivity, useAgents, useDashboard } from "@/lib/queries";
import { cn, orUnavailable, timeAgo } from "@/lib/utils";

const BAR: Record<string, string> = {
  backlog: "bg-zinc-300 dark:bg-zinc-600",
  pending: "bg-sky-400",
  in_progress: "bg-indigo-500",
  waiting_approval: "bg-amber-400",
  waiting_job: "bg-sky-400",
  blocked: "bg-red-400",
  completed: "bg-emerald-500",
  failed: "bg-red-600",
  cancelled: "bg-zinc-400",
};

function SaveExport({ pid, wid }: { pid: string; wid: string }) {
  const save = useMutation({
    mutationFn: () => api.post<{ path: string }>(`/api/projects/${pid}/workflows/${wid}/export/save`, {}),
  });
  if (save.data)
    return (
      <Link
        className="text-emerald-700 hover:underline dark:text-emerald-400"
        to={`/p/${pid}/files?path=${encodeURIComponent(save.data.path)}`}
      >
        saved to {save.data.path}
      </Link>
    );
  return (
    <button
      type="button"
      className="text-indigo-600 hover:underline disabled:opacity-50 dark:text-indigo-400"
      onClick={() => save.mutate()}
      disabled={save.isPending}
      title="Save the export into this project's Files (exports/)"
    >
      {save.isError ? "save failed, retry" : "save to Files"}
    </button>
  );
}

function Stat({
  label,
  value,
  hint,
  testid,
}: {
  label: string;
  value: React.ReactNode;
  hint?: string;
  testid?: string;
}) {
  return (
    <div className="px-4 py-3" data-testid={testid}>
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="mt-1 text-xl font-semibold tracking-tight tabular-nums">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-zinc-400">{hint}</div>}
    </div>
  );
}

/** `embedded`: the usage part only (numbers, plan limits, workflows, reports), for the Project
 * settings sheet. */
export function DashboardPage({ embedded = false }: { embedded?: boolean }) {
  const pid = usePid();
  const project = useProject();
  const { data: d } = useDashboard(pid);
  const { data: agents } = useAgents(pid);
  const { data: activity } = useActivity(pid);
  if (!d) return null;
  const total = Object.values(d.task_counts).reduce((a, b) => a + (b ?? 0), 0);
  const done = d.task_counts.completed ?? 0;
  const sim = d.usage.simulated_calls === d.usage.calls && d.usage.calls > 0;

  return (
    <div className={embedded ? "" : "h-full overflow-y-auto"}>
      {!embedded && <PageHeader title="Dashboard" description={project?.description} />}
      <div className={embedded ? "space-y-4" : "space-y-4 p-4 sm:p-6"}>
        <div
          className={cn(
            "rounded-lg border border-zinc-200 px-4 py-3 dark:border-zinc-800",
            embedded && "hidden",
          )}
        >
          <div className="text-xs text-zinc-500">Current goal</div>
          <div className="mt-1 text-sm font-medium">
            {d.current_goal ?? "No goal yet. Start one from Group Chat."}
          </div>
        </div>
        <div className="grid grid-cols-2 divide-x divide-y divide-zinc-200 rounded-lg border border-zinc-200 sm:grid-cols-3 lg:grid-cols-6 lg:divide-y-0 dark:divide-zinc-800 dark:border-zinc-800">
          <Stat label="Tasks completed" value={`${done}/${total}`} />
          <Stat label="Pending approvals" value={d.pending_approvals} testid="stat-approvals" />
          <Stat
            label="Model calls"
            value={d.usage.calls}
            hint={d.usage.simulated_calls ? `${d.usage.simulated_calls} simulated` : undefined}
          />
          <Stat label="Failed calls" value={d.usage.failed_calls} />
          <Stat
            label="Tokens (in / out)"
            value={
              d.usage.tokens_in === null ? (
                <span className="text-sm text-zinc-400">unavailable</span>
              ) : (
                `${d.usage.tokens_in} / ${d.usage.tokens_out}`
              )
            }
            hint={sim ? "Mock calls report no usage" : undefined}
            testid="stat-tokens"
          />
          <Stat
            label="Est. API cost"
            value={
              d.usage.cost_usd === null ? (
                <span className="text-sm text-zinc-400">unavailable</span>
              ) : (
                orUnavailable(d.usage.cost_usd, (n) => `$${n.toFixed(4)}`)
              )
            }
            hint={
              d.usage.cost_usd === null
                ? "Needs reported tokens + a price in config/pricing.json"
                : "Estimate from list prices"
            }
          />
        </div>

        {project?.mode === "subscription" && agents && <PlanUsage agents={agents} />}

        {!embedded && (
          <Section title="Task progress">
            <div className="space-y-2 px-3 py-3">
              <div className="flex h-2 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
                {TASK_COLUMNS.map((c) => {
                  const n = d.task_counts[c.status] ?? 0;
                  return n ? (
                    <div
                      key={c.status}
                      className={BAR[c.status]}
                      style={{ width: `${(n / total) * 100}%` }}
                      title={`${c.label}: ${n}`}
                    />
                  ) : null;
                })}
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-500">
                {TASK_COLUMNS.filter((c) => d.task_counts[c.status]).map((c) => (
                  <span key={c.status} className="inline-flex items-center gap-1.5">
                    <span className={`h-2 w-2 rounded-full ${BAR[c.status]}`} />
                    {c.label} {d.task_counts[c.status]}
                  </span>
                ))}
                {total === 0 && <span>No tasks yet.</span>}
              </div>
            </div>
          </Section>
        )}

        <div className={cn("grid gap-4", !embedded && "lg:grid-cols-2")}>
          <Section title="Workflows">
            {d.workflows.length === 0 ? (
              <Empty>No workflows yet.</Empty>
            ) : (
              <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {d.workflows.map((w) => (
                  <li key={w.id} className="px-3 py-2.5 text-sm">
                    <div className="flex items-center gap-2">
                      <WorkflowStatusBadge status={w.status} />
                      <span className="truncate">{w.goal}</span>
                    </div>
                    <div className="mt-1 text-[11px] text-zinc-500">
                      {timeAgo(w.created_at)} · {w.iterations} calls · revision {w.revision}
                      {w.report_path && (
                        <>
                          {" · "}
                          <Link
                            className="text-indigo-600 hover:underline dark:text-indigo-400"
                            to={`/p/${pid}/files?path=${encodeURIComponent(w.report_path)}`}
                          >
                            report
                          </Link>
                        </>
                      )}
                      {" · "}
                      <a
                        className="text-indigo-600 hover:underline dark:text-indigo-400"
                        href={`/api/projects/${pid}/workflows/${w.id}/export`}
                        download
                      >
                        export
                      </a>
                      {" · "}
                      <SaveExport pid={pid} wid={w.id} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          {!embedded && (
            <Section title="Agents">
              <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {agents?.map((a) => (
                  <li key={a.id} className="flex items-center gap-3 px-3 py-2.5">
                    <AgentAvatar agent={a} />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium">{a.name}</div>
                      <div className="text-[11px] text-zinc-500">{engineLabel(a, project?.mode)}</div>
                    </div>
                    <span className="text-xs text-zinc-500">
                      {a.status === "working" ? "Working" : "Idle"}
                    </span>
                  </li>
                ))}
              </ul>
            </Section>
          )}
          <Section title="Research outputs">
            {d.reports.length === 0 ? (
              <Empty>Reports appear here when a workflow completes.</Empty>
            ) : (
              <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {d.reports.map((r) => (
                  <li key={r} className="px-3 py-2 text-sm">
                    <Link
                      className="text-indigo-600 hover:underline dark:text-indigo-400"
                      to={`/p/${pid}/files?path=${encodeURIComponent(r)}`}
                    >
                      {r}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          {!embedded && (
            <Section title="Recent activity">
              <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {(activity ?? []).slice(0, 8).map((e) => (
                  <li key={e.id} className="flex gap-2 px-3 py-2 text-xs">
                    <span className="w-16 shrink-0 text-zinc-400">{timeAgo(e.created_at)}</span>
                    <span className="text-zinc-700 dark:text-zinc-300">{e.summary}</span>
                  </li>
                ))}
              </ul>
            </Section>
          )}
        </div>
      </div>
    </div>
  );
}
