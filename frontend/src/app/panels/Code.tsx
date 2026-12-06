import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { AgentAvatar } from "@/components/agent";
import { JobRow } from "@/components/JobList";
import { TaskStatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorNote, Section } from "@/components/ui/page";
import { api, p } from "@/lib/api";
import { useAgentMap, usePid, useProject } from "@/lib/project";
import { useBranches, useJobs } from "@/lib/queries";
import type { Branch } from "@/lib/types";
import { cn, humanize, timeAgo } from "@/lib/utils";

const ACTIVE = ["running", "waiting_approval", "waiting_job", "waiting_input", "paused"];

/** A unified diff with added and removed lines coloured. */
export function DiffView({ text }: { text: string }) {
  return (
    <pre className="max-h-[32rem] overflow-auto rounded-md border border-zinc-200 bg-zinc-50 p-2 text-xs leading-5 dark:border-zinc-800 dark:bg-zinc-900">
      {text.split("\n").map((line, i) => (
        <div
          key={i}
          className={cn(
            "whitespace-pre",
            line.startsWith("+") &&
              !line.startsWith("+++") &&
              "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300",
            line.startsWith("-") &&
              !line.startsWith("---") &&
              "bg-red-50 text-red-800 dark:bg-red-500/10 dark:text-red-300",
            line.startsWith("@@") && "text-sky-700 dark:text-sky-300",
            (line.startsWith("diff --git") || line.startsWith("+++") || line.startsWith("---")) &&
              "font-semibold text-zinc-600 dark:text-zinc-300",
          )}
        >
          {line || " "}
        </div>
      ))}
    </pre>
  );
}

function BranchCard({ pid, b, repo }: { pid: string; b: Branch; repo: string }) {
  const qc = useQueryClient();
  const agents = useAgentMap(pid);
  const [showDiff, setShowDiff] = useState(false);
  const diff = useQuery({
    queryKey: ["diff", pid, b.task_id, b.commit],
    queryFn: () => api.get<{ diff: string; diffstat: string }>(p(pid, `/tasks/${b.task_id}/diff`)),
    enabled: showDiff && !!b.commit && !b.removed,
  });
  const remove = useMutation({
    mutationFn: () => api.post<{ removed: string[] }>(p(pid, `/tasks/${b.task_id}/branch/remove`), {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["branches", pid] }),
  });
  const agent = b.assignee_id ? agents[b.assignee_id] : undefined;
  const active = ACTIVE.includes(b.workflow_status);
  const base = b.base ? b.base.slice(0, 10) : "";
  return (
    <article
      className="rounded-lg border border-zinc-200 dark:border-zinc-800"
      aria-label={`Branch ${b.branch}`}
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-zinc-200 px-4 py-2.5 dark:border-zinc-800">
        <AgentAvatar agent={agent} size="sm" />
        <code className="text-sm font-semibold">{b.branch}</code>
        <TaskStatusBadge status={b.task_status} />
        {b.removed ? (
          <Badge tone="zinc">Removed</Badge>
        ) : (
          !b.present && <Badge tone="amber">Worktree missing</Badge>
        )}
        <span className="flex-1" />
        <span className="text-xs text-zinc-500">{timeAgo(b.created_at)}</span>
      </header>
      <div className="space-y-2 px-4 py-3 text-sm">
        <p>
          <span className="font-medium">{b.task_key}</span> {b.task_title}
          <span className="block truncate text-xs text-zinc-500">Goal: {b.workflow_goal}</span>
        </p>
        <p className="text-xs">
          {b.in_place ? (
            (b.applied ?? []).length > 0 ? (
              <>
                Written to your folder:{" "}
                {(b.applied ?? []).map((f) => (
                  <code key={f} className="mr-1">
                    {f}
                  </code>
                ))}
              </>
            ) : (
              "Nothing was written to your folder."
            )
          ) : b.commit ? (
            <>
              Commit <code>{b.commit.slice(0, 10)}</code> on top of <code>{base}</code>:{" "}
              {b.files.map((f) => (
                <code key={f} className="mr-1">
                  {f}
                </code>
              ))}
            </>
          ) : (
            "No commit (the task changed nothing that was kept)."
          )}
        </p>
        {(b.conflicts ?? []).length > 0 && (
          <ul className="text-xs text-amber-700 dark:text-amber-300" aria-label="Changes not written">
            {(b.conflicts ?? []).map((r) => (
              <li key={r.path}>
                Not written <code>{r.path}</code>: {r.reason} (the agent's version is in the diff)
              </li>
            ))}
          </ul>
        )}
        {b.rejected.length > 0 && (
          <ul className="text-xs text-red-700 dark:text-red-300" aria-label="Discarded changes">
            {b.rejected.map((r) => (
              <li key={r.path}>
                Discarded <code>{r.path}</code>: {r.reason}
              </li>
            ))}
          </ul>
        )}
        {b.tests.length > 0 && (
          <p className="flex flex-wrap items-center gap-2 text-xs">
            Tests run by Coralfish:
            {b.tests.map((x) => (
              <Badge key={x.command} tone={x.status === "succeeded" ? "emerald" : "red"}>
                {x.command}: {humanize(x.status)}
              </Badge>
            ))}
          </p>
        )}
        {b.diffstat && (
          <pre className="overflow-x-auto rounded-md bg-zinc-50 p-2 text-xs dark:bg-zinc-900">
            {b.diffstat}
          </pre>
        )}
        {!b.removed && b.commit && !b.in_place && (
          <details className="text-xs">
            <summary className="cursor-pointer text-zinc-500">Inspect or merge it yourself</summary>
            <pre className="mt-1 overflow-x-auto rounded-md bg-zinc-50 p-2 dark:bg-zinc-900">
              {`git -C ${repo} diff ${base}..${b.branch}\ngit -C ${repo} merge --no-ff ${b.branch}`}
            </pre>
          </details>
        )}
        <div className="flex flex-wrap gap-2">
          {b.commit && !b.removed && (
            <Button size="sm" onClick={() => setShowDiff(!showDiff)} aria-expanded={showDiff}>
              {showDiff ? "Hide diff" : "View diff"}
            </Button>
          )}
          {!b.removed && (
            <Button
              size="sm"
              variant="danger"
              disabled={active || remove.isPending}
              title={active ? "The workflow is still active" : undefined}
              onClick={() => {
                if (
                  window.confirm(
                    b.in_place
                      ? "Delete the agent's working copy? Your folder is not touched."
                      : `Delete branch ${b.branch} and its worktree from ${repo}? Work that is not merged is lost.`,
                  )
                )
                  remove.mutate();
              }}
            >
              {b.in_place ? "Delete working copy" : "Delete branch"}
            </Button>
          )}
        </div>
        <ErrorNote error={remove.error ?? diff.error} />
        {showDiff && diff.data && <DiffView text={diff.data.diff} />}
      </div>
    </article>
  );
}

/** Code & runs: branches written by coding agents and every test or experiment run. */
export function CodePanel() {
  const pid = usePid();
  const project = useProject();
  const { data: branches } = useBranches(pid);
  const { data: jobs } = useJobs(pid);
  return (
    <div>
      <div className="space-y-6">
        <Section title="Branches">
          <div className="space-y-3 p-4">
            {!project?.repo_path && project?.folder.placement !== "folder" && (
              <p className="text-sm text-zinc-500">No repository is attached.</p>
            )}
            {(project?.repo_path || project?.folder.placement === "folder") &&
              (branches ?? []).length === 0 && (
                <p className="text-sm text-zinc-500">No coding task has run yet.</p>
              )}
            {(branches ?? []).map((b) => (
              <BranchCard key={b.task_id} pid={pid} b={b} repo={project?.repo_path ?? ""} />
            ))}
          </div>
        </Section>
        <Section title="Experiment runs">
          <ul className="space-y-1.5 p-4" aria-label="All experiment runs">
            {(jobs ?? []).length === 0 && <li className="text-sm text-zinc-500">No runs yet.</li>}
            {(jobs ?? []).map((j) => (
              <JobRow key={j.id} pid={pid} job={j} />
            ))}
          </ul>
        </Section>
      </div>
    </div>
  );
}
