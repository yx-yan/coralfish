import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/lib/api";
import { PlanUsage } from "@/components/PlanUsage";
import { WorkflowStatusBadge } from "@/components/status";
import { Empty, Section } from "@/components/ui/page";
import { usePid, useProject } from "@/lib/project";
import { useAgents, useDashboard } from "@/lib/queries";
import { orUnavailable, timeAgo } from "@/lib/utils";

function SaveExport({ pid, wid }: { pid: string; wid: string }) {
  const save = useMutation({
    mutationFn: () => api.post<{ path: string }>(`/api/projects/${pid}/workflows/${wid}/export/save`, {}),
  });
  if (save.data)
    return (
      <Link
        className="text-emerald-700 hover:underline dark:text-emerald-400"
        to={`/p/${pid}?file=${encodeURIComponent(save.data.path)}`}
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

/** Project settings → Usage & workflows: numbers, plan limits, workflows (export, save to Files) and
 * reports. */
export function UsagePanel() {
  const pid = usePid();
  const project = useProject();
  const { data: d } = useDashboard(pid);
  const { data: agents } = useAgents(pid);
  if (!d) return null;
  const total = Object.values(d.task_counts).reduce((a, b) => a + (b ?? 0), 0);
  const done = d.task_counts.completed ?? 0;
  const sim = d.usage.simulated_calls === d.usage.calls && d.usage.calls > 0;

  return (
    <div>
      <div className="space-y-4">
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

        <div className="grid gap-4">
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
                            to={`/p/${pid}?file=${encodeURIComponent(w.report_path)}`}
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
          <Section title="Research outputs">
            {d.reports.length === 0 ? (
              <Empty>Reports appear here when a workflow completes.</Empty>
            ) : (
              <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {d.reports.map((r) => (
                  <li key={r} className="px-3 py-2 text-sm">
                    <Link
                      className="text-indigo-600 hover:underline dark:text-indigo-400"
                      to={`/p/${pid}?file=${encodeURIComponent(r)}`}
                    >
                      {r}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>
      </div>
    </div>
  );
}
