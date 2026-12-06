import { X } from "lucide-react";
import { useState } from "react";
import { AgentAvatar } from "@/components/agent";
import { JobList } from "@/components/JobList";
import { Markdown } from "@/components/Markdown";
import { PRIORITY_TONE, TASK_COLUMNS, TaskStatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { PageHeader } from "@/components/ui/page";
import { useAgentMap, usePid } from "@/lib/project";
import { useTask, useTasks, useWorkflows } from "@/lib/queries";
import type { Task } from "@/lib/types";
import { clock, cn, humanize, timeAgo } from "@/lib/utils";

const TOOL_TONE = {
  executed: "emerald",
  denied: "red",
  failed: "red",
  rejected: "zinc",
  awaiting_approval: "amber",
  proposed: "sky",
} as const;

function TaskCard({ t, onOpen, keys }: { t: Task; onOpen: () => void; keys: Record<string, string> }) {
  const agents = useAgentMap(usePid());
  return (
    <button
      type="button"
      onClick={onOpen}
      data-testid="task-card"
      className="w-full rounded-md border border-zinc-200 bg-white p-2.5 text-left shadow-xs hover:border-zinc-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-zinc-700"
    >
      <div className="flex items-center gap-1.5 text-[11px] text-zinc-500">
        <span className="font-mono">{t.key}</span>
        {t.revision > 0 && <span>r{t.revision}</span>}
        <Badge tone={PRIORITY_TONE[t.priority]} className="ml-auto">
          {t.priority}
        </Badge>
      </div>
      <div className="mt-1 text-sm leading-snug font-medium">{t.title}</div>
      <div className="mt-2 flex items-center gap-1.5 text-[11px] text-zinc-500">
        <AgentAvatar agent={t.assignee_id ? agents[t.assignee_id] : null} size="sm" />
        {t.assignee_id && agents[t.assignee_id] ? `@${agents[t.assignee_id].handle}` : "Unassigned"}
        {t.depends_on.length > 0 && (
          <span className="ml-auto">after {t.depends_on.map((d) => keys[d] ?? "?").join(", ")}</span>
        )}
      </div>
    </button>
  );
}

function TaskDetail({
  pid,
  id,
  onClose,
  keys,
  inline = false,
}: {
  pid: string;
  id: string;
  onClose: () => void;
  keys: Record<string, string>;
  /** In place of the list (inside a sheet) instead of a side panel over the page. */
  inline?: boolean;
}) {
  const { data: t } = useTask(pid, id);
  const agents = useAgentMap(pid);
  if (!t) return null;
  const agent = t.assignee_id ? agents[t.assignee_id] : undefined;
  return (
    <div
      className={inline ? "" : "fixed inset-0 z-30 flex justify-end"}
      role={inline ? "region" : "dialog"}
      aria-label={`Task ${t.key}`}
    >
      {!inline && <div className="absolute inset-0 bg-black/20" onClick={onClose} />}
      <div
        className={
          inline
            ? ""
            : "relative h-full w-full max-w-2xl overflow-y-auto border-l border-zinc-200 bg-white shadow-xl dark:border-zinc-800 dark:bg-zinc-950"
        }
      >
        <div
          className={cn(
            "flex items-start gap-3",
            inline
              ? "pb-2"
              : "sticky top-0 border-b border-zinc-200 bg-white px-5 py-3 dark:border-zinc-800 dark:bg-zinc-950",
          )}
        >
          {inline && (
            <button
              type="button"
              onClick={onClose}
              className="mt-0.5 shrink-0 text-[13px] text-ros-muted hover:text-ros-ink"
            >
              ← All tasks
            </button>
          )}
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-xs text-zinc-500">
              <span className="font-mono">{t.key}</span> <span className="font-mono">{t.id}</span>
            </div>
            <h2 className="mt-0.5 text-base font-semibold">{t.title}</h2>
          </div>
          {!inline && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="rounded p-1 hover:bg-zinc-100 dark:hover:bg-zinc-800"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
        <div className={cn("space-y-5 text-sm", inline ? "py-2" : "px-5 py-4")}>
          <dl className="grid grid-cols-[130px_1fr] gap-y-2">
            <dt className="text-zinc-500">Status</dt>
            <dd>
              <TaskStatusBadge status={t.status} />
            </dd>
            <dt className="text-zinc-500">Assigned agent</dt>
            <dd className="flex items-center gap-2">
              <AgentAvatar agent={agent} size="sm" /> {agent?.name ?? "—"}
            </dd>
            <dt className="text-zinc-500">Priority</dt>
            <dd>
              <Badge tone={PRIORITY_TONE[t.priority]}>{t.priority}</Badge>
            </dd>
            <dt className="text-zinc-500">Dependencies</dt>
            <dd>{t.depends_on.length ? t.depends_on.map((d) => keys[d] ?? d).join(", ") : "None"}</dd>
            <dt className="text-zinc-500">Attempts</dt>
            <dd>{t.attempts}</dd>
            <dt className="text-zinc-500">Created / updated</dt>
            <dd>
              {new Date(t.created_at).toLocaleString()} / {timeAgo(t.updated_at)}
            </dd>
          </dl>
          <section>
            <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Description</h3>
            <p className="whitespace-pre-wrap">{t.description}</p>
          </section>
          <section>
            <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Acceptance criteria</h3>
            <ul className="list-disc space-y-0.5 pl-5">
              {t.acceptance_criteria.map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
          </section>
          {t.grants && t.grants.length > 0 && (
            <section>
              <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Permissions</h3>
              <ul className="space-y-1" aria-label="Task permissions">
                {t.grants.map((g, i) => (
                  <li key={i} className="flex flex-wrap items-center gap-2">
                    <code className="text-xs">{g.capability}</code>
                    <span className="text-xs text-zinc-500">{g.scope.join(", ") || "-"}</span>
                    <Badge
                      tone={g.status === "granted" ? "emerald" : g.status === "pending" ? "amber" : "red"}
                    >
                      {g.status}
                    </Badge>
                    <span className="text-xs text-zinc-400">
                      {g.source === "human"
                        ? "approved by you"
                        : g.source === "default"
                          ? "default"
                          : "by manager"}
                    </span>
                    {g.status === "refused" && g.decision && (
                      <span className="text-xs text-zinc-500">({g.decision})</span>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {t.output_data.code && (
            <section>
              <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Code</h3>
              <p className="text-xs">
                Branch <code>{t.output_data.code.branch}</code>
                {t.output_data.code.commit ? (
                  <>
                    {" "}
                    at <code>{t.output_data.code.commit.slice(0, 10)}</code>
                  </>
                ) : (
                  " (no commit)"
                )}
              </p>
              {t.output_data.code.diffstat && (
                <pre className="mt-1 overflow-x-auto rounded-md bg-zinc-50 p-2 text-xs dark:bg-zinc-900">
                  {t.output_data.code.diffstat}
                </pre>
              )}
              {(t.output_data.code.rejected ?? []).length > 0 && (
                <ul
                  className="mt-1 space-y-0.5 text-xs text-red-700 dark:text-red-300"
                  aria-label="Discarded changes"
                >
                  {t.output_data.code.rejected!.map((r) => (
                    <li key={r.path}>
                      Discarded <code>{r.path}</code>: {r.reason}
                    </li>
                  ))}
                </ul>
              )}
              {(t.output_data.code.tests ?? []).length > 0 && (
                <ul className="mt-1 space-y-0.5 text-xs" aria-label="Tests run by Coralfish">
                  {t.output_data.code.tests!.map((x) => (
                    <li key={x.command}>
                      Tests <code>{x.command}</code>:{" "}
                      <Badge tone={x.status === "succeeded" ? "emerald" : "red"}>{humanize(x.status)}</Badge>
                      {x.exit_code != null && <span className="text-zinc-500"> exit {x.exit_code}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
          <JobList pid={pid} taskId={t.id} />
          {t.feedback && (
            <section>
              <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Human feedback</h3>
              <p>{t.feedback}</p>
            </section>
          )}
          {t.error && (
            <div className="rounded-md bg-red-50 px-3 py-2 text-red-700 dark:bg-red-500/10 dark:text-red-300">
              {t.error}
            </div>
          )}
          {t.output_data.tool_calls && t.output_data.tool_calls.length > 0 && (
            <section>
              <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Tool calls</h3>
              <ul className="space-y-1">
                {t.output_data.tool_calls.map((c, i) => (
                  <li key={i} className="flex flex-wrap items-center gap-2 text-xs">
                    <Badge tone={TOOL_TONE[c.state]}>{humanize(c.state)}</Badge>
                    <code>{c.tool}</code> <span className="text-zinc-500">{c.args.path}</span>
                    {c.error && <span className="text-red-600">{c.error}</span>}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {t.output && (
            <section>
              <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Output</h3>
              <div className="rounded-md border border-zinc-200 p-3 dark:border-zinc-800">
                <Markdown>{t.output}</Markdown>
              </div>
            </section>
          )}
          <section>
            <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Execution log</h3>
            <ol className="space-y-1 border-l border-zinc-200 pl-3 text-xs dark:border-zinc-800">
              {t.logs?.map((l) => (
                <li key={l.id}>
                  <span className="text-zinc-400">{clock(l.created_at)}</span>{" "}
                  <span className="font-medium">{l.actor}</span>{" "}
                  <span className="text-zinc-600 dark:text-zinc-400">{l.summary}</span>
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>
    </div>
  );
}

function WorkflowFilter({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { data: workflows } = useWorkflows(usePid());
  return (
    <select
      className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs dark:border-zinc-800 dark:bg-zinc-900"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-label="Workflow filter"
    >
      <option value="latest">Latest workflow</option>
      <option value="all">All workflows</option>
      {workflows?.map((w) => (
        <option key={w.id} value={w.id}>
          {w.goal.slice(0, 60)}
        </option>
      ))}
    </select>
  );
}

/** Project settings → Tasks (docs/redesign-v2.md 4): one row per task, grouped by status, for
 * debugging what the canvas shows as cards; a row opens the full task detail in place. */
function CompactTaskList({
  tasks,
  keys,
  wf,
  onWf,
}: {
  tasks: Task[];
  keys: Record<string, string>;
  wf: string;
  onWf: (v: string) => void;
}) {
  const pid = usePid();
  const agents = useAgentMap(pid);
  const [open, setOpen] = useState<string | null>(null);
  if (open) return <TaskDetail pid={pid} id={open} keys={keys} onClose={() => setOpen(null)} inline />;
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <span className="mr-auto text-xs text-ros-muted">
          {tasks.length} {tasks.length === 1 ? "task" : "tasks"}
        </span>
        <WorkflowFilter value={wf} onChange={onWf} />
      </div>
      {tasks.length === 0 && <p className="text-sm text-ros-muted">No tasks yet.</p>}
      {TASK_COLUMNS.map((c) => {
        const items = tasks.filter((t) => t.status === c.status);
        if (!items.length) return null;
        return (
          <section key={c.status} aria-label={c.label}>
            <h3 className="mb-1 text-xs font-medium text-ros-muted">
              {c.label} · {items.length}
            </h3>
            <ul className="divide-y divide-ros-line rounded-xl border border-ros-line">
              {items.map((t) => {
                const agent = t.assignee_id ? agents[t.assignee_id] : undefined;
                return (
                  <li key={t.id}>
                    <button
                      type="button"
                      data-testid="task-row"
                      onClick={() => setOpen(t.id)}
                      className="flex min-h-10 w-full items-center gap-2.5 px-3 py-2 text-left text-sm hover:bg-ros-hover"
                    >
                      <span className="w-8 shrink-0 font-code text-xs text-ros-muted">{t.key}</span>
                      <span className="min-w-0 flex-1 truncate">{t.title}</span>
                      {t.depends_on.length > 0 && (
                        <span className="hidden shrink-0 text-xs text-ros-muted sm:inline">
                          after {t.depends_on.map((d) => keys[d] ?? "?").join(", ")}
                        </span>
                      )}
                      <span className="flex shrink-0 items-center gap-1.5 text-xs text-ros-muted">
                        <AgentAvatar agent={agent ?? null} size="sm" />
                        {agent ? `@${agent.handle}` : "Unassigned"}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

/** `embedded`: the compact list inside the Project settings sheet instead of the board. */
export function TasksPage({ embedded = false }: { embedded?: boolean }) {
  const pid = usePid();
  const { data: tasks } = useTasks(pid);
  const { data: workflows } = useWorkflows(pid);
  const [wf, setWf] = useState<string>("latest");
  const [open, setOpen] = useState<string | null>(null);
  const wfId = wf === "latest" ? workflows?.[0]?.id : wf === "all" ? undefined : wf;
  const shown = (tasks ?? []).filter((t) => !wfId || t.workflow_id === wfId);
  const keys = Object.fromEntries((tasks ?? []).map((t) => [t.id, t.key]));
  if (embedded) return <CompactTaskList tasks={shown} keys={keys} wf={wf} onWf={setWf} />;

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Task Board"
        description="Every task is a persisted record created by the Research Manager's plan."
        actions={<WorkflowFilter value={wf} onChange={setWf} />}
      />
      <div className="flex min-h-0 flex-1 gap-3 overflow-x-auto p-4 sm:p-6">
        {TASK_COLUMNS.map((c) => {
          const items = shown.filter((t) => t.status === c.status);
          return (
            <div
              key={c.status}
              className={cn(
                "flex w-64 shrink-0 flex-col rounded-lg bg-zinc-50 dark:bg-zinc-900/50",
                !items.length && "opacity-70",
              )}
              data-testid={`column-${c.status}`}
            >
              <div className="flex items-center justify-between px-3 py-2 text-xs font-medium">
                <span>{c.label}</span>
                <span className="text-zinc-400">{items.length}</span>
              </div>
              <div className="flex-1 space-y-2 overflow-y-auto px-2 pb-2">
                {items.map((t) => (
                  <TaskCard key={t.id} t={t} keys={keys} onOpen={() => setOpen(t.id)} />
                ))}
              </div>
            </div>
          );
        })}
      </div>
      {open && <TaskDetail pid={pid} id={open} keys={keys} onClose={() => setOpen(null)} />}
    </div>
  );
}
