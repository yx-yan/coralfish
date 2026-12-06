import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, FileText, MessageSquareWarning, ShieldAlert, X } from "lucide-react";
import { useState } from "react";
import { api, p } from "@/lib/api";
import type { Agent, Approval, Task } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";
import { AgentAvatar } from "./agent";
import { Markdown } from "./Markdown";
import { ApprovalStatusBadge } from "./status";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { ErrorNote } from "./ui/page";
import { Textarea } from "./ui/field";

const RISK_TONE = { low: "zinc", medium: "amber", high: "red" } as const;

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-[140px_1fr] sm:gap-3">
      <dt className="text-xs font-medium text-zinc-500">{label}</dt>
      <dd className="text-sm text-zinc-800 dark:text-zinc-200">{children}</dd>
    </div>
  );
}

export function ApprovalCard({
  pid,
  approval: a,
  agent,
  task,
}: {
  pid: string;
  approval: Approval;
  agent?: Agent;
  task?: Task;
}) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const [showPreview, setShowPreview] = useState(false);
  const decide = useMutation({
    mutationFn: (decision: "approve" | "reject" | "request_changes") =>
      api.post<Approval>(p(pid, `/approvals/${a.id}/decision`), { decision, note }),
    // The same records as the v2 decision buttons (`useDecide`): the canvas and logs show approvals too.
    onSuccess: () => {
      for (const k of ["approvals", "canvas", "worklog", "agent-status", "agents"])
        qc.invalidateQueries({ queryKey: [k, pid] });
    },
  });
  const pending = a.status === "pending";

  return (
    <article
      data-testid="approval-card"
      className={cn(
        "rounded-lg border bg-white dark:bg-zinc-900/40",
        pending
          ? "border-amber-300 shadow-sm dark:border-amber-500/40"
          : "border-zinc-200 dark:border-zinc-800",
      )}
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-zinc-200 px-4 py-2.5 dark:border-zinc-800">
        {a.kind === "tool" || a.kind === "grant" || a.kind === "job" ? (
          <ShieldAlert className="h-4 w-4 text-amber-600" />
        ) : (
          <MessageSquareWarning className="h-4 w-4 text-indigo-600" />
        )}
        <h3 className="min-w-0 flex-1 truncate text-sm font-semibold">{a.title}</h3>
        <Badge tone={a.kind === "decision" ? "indigo" : "amber"}>
          {a.kind === "tool"
            ? "Gated action"
            : a.kind === "grant"
              ? "Permission request"
              : a.kind === "job"
                ? "Experiment run"
                : "Research decision"}
        </Badge>
        <ApprovalStatusBadge status={a.status} />
      </header>
      <dl className="space-y-2.5 px-4 py-3">
        <Row label="Requested by">
          <span className="inline-flex items-center gap-2">
            <AgentAvatar agent={agent} size="sm" />
            {agent ? `${agent.name} (@${agent.handle})` : "Unknown agent"}
            <span className="text-xs text-zinc-500">· {timeAgo(a.created_at)}</span>
          </span>
        </Row>
        {task && (
          <Row label="Related task">
            <span className="font-mono text-xs text-zinc-500">{task.key}</span> {task.title}
          </Row>
        )}
        <Row label="Proposed action">
          <Markdown>{a.proposed_action}</Markdown>
        </Row>
        {a.reason && <Row label="Reason">{a.reason}</Row>}
        {a.alternatives.length > 0 && (
          <Row label="Alternatives">
            <ul className="list-disc space-y-0.5 pl-4">
              {a.alternatives.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </Row>
        )}
        {a.expected_outcome && <Row label="Expected outcome">{a.expected_outcome}</Row>}
        <Row label="Risk">
          <span className="inline-flex flex-wrap items-center gap-2">
            <Badge tone={RISK_TONE[a.risk_level]}>{a.risk_level} risk</Badge>
            {a.risk}
          </span>
        </Row>
        <Row label="Estimated cost">{a.estimated_cost ?? "unavailable"}</Row>
        {a.payload.preview !== undefined && (
          <Row label="Content">
            <button
              type="button"
              className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
              onClick={() => setShowPreview((v) => !v)}
            >
              <FileText className="h-3.5 w-3.5" />
              {showPreview ? "Hide" : "Show"} file content ({a.payload.args?.path})
            </button>
            {showPreview && (
              <div className="mt-2 max-h-80 overflow-auto rounded-md border border-zinc-200 p-3 dark:border-zinc-800">
                <Markdown>{a.payload.preview}</Markdown>
              </div>
            )}
          </Row>
        )}
        {a.decision_note && <Row label="Your note">{a.decision_note}</Row>}
      </dl>
      {pending && (
        <footer className="space-y-2 border-t border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <Textarea
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Optional note. Required when requesting changes."
            aria-label="Decision note"
          />
          <ErrorNote error={decide.error} />
          <div className="flex flex-wrap gap-2">
            <Button variant="success" disabled={decide.isPending} onClick={() => decide.mutate("approve")}>
              <Check className="h-4 w-4" /> Approve
            </Button>
            {a.kind !== "grant" && (
              <Button
                disabled={decide.isPending || !note.trim()}
                onClick={() => decide.mutate("request_changes")}
              >
                Request changes
              </Button>
            )}
            <Button
              variant="ghost"
              className="text-red-600 dark:text-red-400"
              disabled={decide.isPending}
              onClick={() => decide.mutate("reject")}
            >
              <X className="h-4 w-4" /> Reject
            </Button>
          </div>
        </footer>
      )}
    </article>
  );
}
