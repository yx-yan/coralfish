import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { Markdown } from "@/components/Markdown";
import { api, p } from "@/lib/api";
import type { WorkStep } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "@/ui/Button";
import { ApprovalDetails } from "../approvals/ApprovalDetails";
import { useDecide } from "../useDecide";

function Diff({ pid, taskId }: { pid: string; taskId: string }) {
  const { data, error } = useQuery({
    queryKey: ["diff", pid, taskId],
    queryFn: () =>
      api.get<{ branch: string; diffstat: string; diff: string }>(p(pid, `/tasks/${taskId}/diff`)),
  });
  if (error) return <p className="text-[13px] text-ros-muted">{(error as Error).message}</p>;
  if (!data) return <p className="text-[13px] text-ros-muted">Loading…</p>;
  return (
    <div>
      <div className="font-code text-xs text-ros-muted">
        {data.branch} · {data.diffstat}
      </div>
      <pre className="mt-2 max-h-[420px] overflow-auto rounded-[14px] border border-ros-line bg-ros-code px-4 py-3 font-code text-[12.5px] leading-[1.7]">
        {data.diff.split("\n").map((line, i) => (
          <div
            key={i}
            className={cn(
              line.startsWith("+") && !line.startsWith("+++") && "text-[var(--ros-agent-2)]",
              line.startsWith("-") && !line.startsWith("---") && "text-[var(--ros-agent-4)]",
              line.startsWith("@@") && "text-ros-muted",
            )}
          >
            {line || " "}
          </div>
        ))}
      </pre>
    </div>
  );
}

function Decide({ pid, id }: { pid: string; id: string }) {
  const decide = useDecide(pid);
  return (
    <div className="mt-3 flex gap-2">
      <Button
        variant="primary"
        size="sm"
        disabled={decide.isPending}
        onClick={() => decide.mutate({ id, decision: "approve" })}
      >
        Approve
      </Button>
      <Button
        variant="ghost"
        size="sm"
        disabled={decide.isPending}
        onClick={() => decide.mutate({ id, decision: "reject" })}
      >
        Reject
      </Button>
      <ApprovalDetails
        pid={pid}
        id={id}
        className="min-h-9 px-2 text-[13px] text-ros-muted hover:text-ros-ink"
      >
        Details
      </ApprovalDetails>
    </div>
  );
}

/** What a step shows when expanded. */
export function StepDetail({ pid, step }: { pid: string; step: WorkStep }) {
  const d = step.detail;
  if (!d) return null;
  switch (d.type) {
    case "markdown":
      return <Markdown className="ros-prose">{d.text}</Markdown>;
    case "text":
      return <p className="text-[13px] whitespace-pre-wrap text-ros-muted">{d.text}</p>;
    case "files":
      return (
        <ul className="flex flex-wrap gap-1.5 font-code text-xs">
          {d.paths.map((x, i) => (
            <li key={i} className="rounded-lg bg-ros-soft px-2.5 py-1">
              {x}
            </li>
          ))}
        </ul>
      );
    case "file":
      return d.exists ? (
        <div>
          {d.preview && (
            <pre className="max-h-[360px] overflow-auto rounded-[14px] border border-ros-line bg-ros-code px-4 py-3 font-code text-[12.5px] leading-[1.7] whitespace-pre-wrap">
              {d.preview}
              {d.truncated ? "\n…" : ""}
            </pre>
          )}
          <Link
            to={`/p/${pid}/files?path=${encodeURIComponent(d.path)}`}
            className="mt-2 inline-block text-[13px] text-ros-muted hover:text-ros-ink"
          >
            Open {d.path}
          </Link>
        </div>
      ) : (
        <p className="text-[13px] text-ros-muted">{d.path} is no longer in the project folder.</p>
      );
    case "diff":
      return <Diff pid={pid} taskId={d.task_id} />;
    case "tests":
      return (
        <ul className="flex flex-col gap-1 font-code text-[12.5px]">
          {d.results.map((r, i) => (
            <li key={i}>
              <span
                className={r.status === "passed" ? "text-[var(--ros-agent-2)]" : "text-[var(--ros-agent-4)]"}
              >
                {r.status === "passed" ? "✓" : "✗"}
              </span>{" "}
              {r.command} <span className="text-ros-muted">{r.status}</span>
            </li>
          ))}
        </ul>
      );
    case "job":
      return (
        <div>
          <div className="text-[13px] text-ros-muted">
            {d.status}
            {d.exit_code !== null && ` · exit ${d.exit_code}`}
            {d.duration_s !== null && ` · ${Math.round(d.duration_s)} s`}
          </div>
          {d.error && <p className="mt-1 text-[13px] text-[var(--ros-agent-4)]">{d.error}</p>}
          {d.log_tail && (
            <pre className="mt-2 max-h-[320px] overflow-auto rounded-[14px] border border-ros-line bg-ros-code px-4 py-3 font-code text-[12px] leading-[1.6] whitespace-pre-wrap">
              {d.log_tail}
            </pre>
          )}
        </div>
      );
    case "approval":
      return (
        <div className="rounded-2xl border border-ros-line bg-ros-card p-4">
          <Markdown className="ros-prose">{d.action}</Markdown>
          {d.reason && <p className="mt-2 text-[13px] text-ros-muted">{d.reason}</p>}
          {d.status === "pending" && <Decide pid={pid} id={d.approval_id} />}
        </div>
      );
  }
}
