import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ClipboardPaste, Download, Pause, Play, RotateCcw, Square } from "lucide-react";
import { Link } from "react-router";
import { api, p } from "@/lib/api";
import type { Workflow } from "@/lib/types";
import { humanize } from "@/lib/utils";
import { WorkflowStatusBadge } from "./status";
import { Button } from "./ui/button";

export function WorkflowBar({ pid, wf }: { pid: string; wf: Workflow }) {
  const qc = useQueryClient();
  const act = useMutation({
    mutationFn: (action: string) => api.post(p(pid, `/workflows/${wf.id}/${action}`)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["workflows", pid] }),
  });
  const open = !["completed", "cancelled"].includes(wf.status);
  return (
    <div
      className="flex flex-wrap items-center gap-2 border-b border-zinc-200 px-4 py-2 text-xs sm:px-6 dark:border-zinc-800"
      data-testid="workflow-bar"
    >
      <WorkflowStatusBadge status={wf.status} />
      <span className="text-zinc-500">
        Phase: <span className="font-medium text-zinc-700 dark:text-zinc-300">{humanize(wf.phase)}</span>
        {wf.revision > 0 && ` · revision ${wf.revision}`} · {wf.iterations}/{wf.limits.max_iterations} model
        calls
      </span>
      <span className="hidden min-w-0 flex-1 truncate text-zinc-400 lg:inline" title={wf.goal}>
        {wf.goal}
      </span>
      <div className="ml-auto flex gap-1">
        <a
          href={p(pid, `/workflows/${wf.id}/export`)}
          download
          title="Download this workflow as one Markdown file"
          className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-zinc-100"
        >
          <Download className="h-3 w-3" /> Export
        </a>
        {wf.status === "running" && (
          <Button size="sm" onClick={() => act.mutate("pause")}>
            <Pause className="h-3 w-3" /> Pause
          </Button>
        )}
        {wf.status === "paused" && (
          <Button size="sm" onClick={() => act.mutate("resume")}>
            <Play className="h-3 w-3" /> Resume
          </Button>
        )}
        {wf.status === "waiting_input" && (
          <Link to={`/p/${pid}/manual`}>
            <Button size="sm" variant="primary">
              <ClipboardPaste className="h-3 w-3" /> Open Manual inbox
            </Button>
          </Link>
        )}
        {wf.status === "failed" && (
          <Button size="sm" onClick={() => act.mutate("retry")}>
            <RotateCcw className="h-3 w-3" /> Retry
          </Button>
        )}
        {open && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              confirm("Stop this workflow? Open tasks and approvals will be cancelled.") &&
              act.mutate("cancel")
            }
          >
            <Square className="h-3 w-3" /> Stop
          </Button>
        )}
      </div>
      {wf.error && wf.status !== "completed" && (
        <div className="w-full text-amber-700 dark:text-amber-400">{wf.error}</div>
      )}
    </div>
  );
}
