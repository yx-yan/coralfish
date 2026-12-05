import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, p } from "@/lib/api";
import { useJobs } from "@/lib/queries";
import type { Job, JobStatus } from "@/lib/types";
import { humanize, timeAgo } from "@/lib/utils";

const TONE: Record<JobStatus, Tone> = {
  awaiting_approval: "amber",
  queued: "sky",
  running: "indigo",
  succeeded: "emerald",
  failed: "red",
  timeout: "red",
  memory: "red",
  error: "red",
  cancelled: "zinc",
  rejected: "zinc",
  interrupted: "amber",
};

const OPEN: JobStatus[] = ["awaiting_approval", "queued", "running"];

export function JobRow({ pid, job }: { pid: string; job: Job }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(job.status === "running");
  const cancel = useMutation({
    mutationFn: () => api.post<Job>(p(pid, `/jobs/${job.id}/cancel`), {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs", pid] }),
  });
  return (
    <li className="rounded-md border border-zinc-200 p-2 text-xs dark:border-zinc-800">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={TONE[job.status]}>{humanize(job.status)}</Badge>
        <span className="font-medium">{job.command}</span>
        <code className="text-zinc-500">{job.id}</code>
        <span className="text-zinc-500">
          round {job.round}
          {job.duration_s != null && ` · ${Math.round(job.duration_s)} s`}
          {job.exit_code != null && ` · exit ${job.exit_code}`}
          {job.peak_mem_mb != null && ` · ${Math.round(job.peak_mem_mb)} MB`}
          {job.started_at && ` · started ${timeAgo(job.started_at)}`}
        </span>
        <span className="flex-1" />
        {OPEN.includes(job.status) && (
          <Button size="sm" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
            Cancel
          </Button>
        )}
        {(job.log_tail || job.error) && (
          <Button size="sm" onClick={() => setOpen(!open)} aria-expanded={open}>
            {open ? "Hide log" : "Log"}
          </Button>
        )}
      </div>
      <code className="mt-1 block break-all text-zinc-600 dark:text-zinc-400">{job.argv.join(" ")}</code>
      {job.branch && <p className="mt-0.5 text-zinc-500">on branch {job.branch}</p>}
      {open && (
        <pre className="mt-1 max-h-64 overflow-auto rounded bg-zinc-50 p-2 whitespace-pre-wrap dark:bg-zinc-900">
          {[job.error, job.log_tail].filter(Boolean).join("\n")}
        </pre>
      )}
    </li>
  );
}

/** Experiment runs of one task (ADR 0008 step 4). */
export function JobList({ pid, taskId }: { pid: string; taskId: string }) {
  const { data } = useJobs(pid);
  const jobs = (data ?? []).filter((j) => j.task_id === taskId);
  if (jobs.length === 0) return null;
  return (
    <section>
      <h3 className="mb-1 text-xs font-semibold text-zinc-500 uppercase">Experiment runs</h3>
      <ul className="space-y-1.5" aria-label="Experiment runs">
        {[...jobs].reverse().map((j) => (
          <JobRow key={j.id} pid={pid} job={j} />
        ))}
      </ul>
    </section>
  );
}
