import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, p } from "@/lib/api";
import type { WorkflowStatus } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "@/ui/Button";

const OPEN: WorkflowStatus[] = [
  "running",
  "waiting_approval",
  "waiting_job",
  "waiting_input",
  "paused",
  "failed",
];

/** Pause, resume, retry, stop (with a confirm step) and export for one workflow. */
export function WorkflowControls({
  pid,
  wid,
  status,
  className,
}: {
  pid: string;
  wid: string;
  status: string;
  className?: string;
}) {
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const act = useMutation({
    mutationFn: (action: "pause" | "resume" | "retry" | "cancel") =>
      api.post(p(pid, `/workflows/${wid}/${action}`)),
    onSettled: () => {
      setConfirm(false);
      for (const k of ["workflows", "canvas", "agent-status", "approvals", "messages"])
        qc.invalidateQueries({ queryKey: [k, pid] });
    },
  });
  const open = OPEN.includes(status as WorkflowStatus);
  if (confirm)
    return (
      <div className={cn("flex items-center gap-1.5", className)} data-nodrag>
        <Button size="sm" onClick={() => act.mutate("cancel")} disabled={act.isPending}>
          Stop workflow
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setConfirm(false)}>
          Keep going
        </Button>
      </div>
    );
  return (
    <div className={cn("flex items-center gap-1.5", className)} data-nodrag>
      {status === "running" && (
        <Button size="sm" variant="ghost" onClick={() => act.mutate("pause")} disabled={act.isPending}>
          Pause
        </Button>
      )}
      {status === "paused" && (
        <Button size="sm" variant="quiet" onClick={() => act.mutate("resume")} disabled={act.isPending}>
          Resume
        </Button>
      )}
      {status === "failed" && (
        <Button size="sm" variant="quiet" onClick={() => act.mutate("retry")} disabled={act.isPending}>
          Retry
        </Button>
      )}
      {open && (
        <Button size="sm" variant="ghost" onClick={() => setConfirm(true)}>
          Stop
        </Button>
      )}
      <a
        href={p(pid, `/workflows/${wid}/export`)}
        download
        title="Download this workflow as one Markdown file"
        className="inline-flex h-9 items-center rounded-lg px-3 text-[13px] font-medium text-ros-muted hover:bg-ros-hover hover:text-ros-ink"
      >
        Export
      </a>
    </div>
  );
}
