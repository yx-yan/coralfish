import type { Approval, MemoryItem, TaskStatus, WorkflowStatus } from "@/lib/types";
import { humanize } from "@/lib/utils";
import { Badge, type Tone } from "./ui/badge";

export const TASK_COLUMNS: { status: TaskStatus; label: string; tone: Tone }[] = [
  { status: "backlog", label: "Backlog", tone: "zinc" },
  { status: "pending", label: "Pending", tone: "sky" },
  { status: "in_progress", label: "In Progress", tone: "indigo" },
  { status: "waiting_approval", label: "Waiting for Approval", tone: "amber" },
  { status: "waiting_job", label: "Waiting for Runs", tone: "sky" },
  { status: "blocked", label: "Blocked", tone: "red" },
  { status: "completed", label: "Completed", tone: "emerald" },
  { status: "failed", label: "Failed", tone: "red" },
  { status: "cancelled", label: "Cancelled", tone: "zinc" },
];

export function TaskStatusBadge({ status }: { status: TaskStatus }) {
  const c = TASK_COLUMNS.find((x) => x.status === status);
  return <Badge tone={c?.tone ?? "zinc"}>{c?.label ?? status}</Badge>;
}

const WF_TONE: Record<WorkflowStatus, Tone> = {
  running: "indigo",
  waiting_approval: "amber",
  waiting_job: "sky",
  waiting_input: "amber",
  paused: "zinc",
  completed: "emerald",
  failed: "red",
  cancelled: "zinc",
};
export function WorkflowStatusBadge({ status }: { status: WorkflowStatus }) {
  return (
    <Badge tone={WF_TONE[status]}>
      {status === "waiting_approval"
        ? "Waiting for approval"
        : status === "waiting_job"
          ? "Waiting for experiment runs"
          : status === "waiting_input"
            ? "Waiting for your manual reply"
            : humanize(status)}
    </Badge>
  );
}

const AP_TONE: Record<Approval["status"], Tone> = {
  pending: "amber",
  approved: "emerald",
  rejected: "red",
  changes_requested: "violet",
  cancelled: "zinc",
};
export function ApprovalStatusBadge({ status }: { status: Approval["status"] }) {
  return <Badge tone={AP_TONE[status]}>{humanize(status)}</Badge>;
}

const MEM: Record<MemoryItem["status"], { tone: Tone; label: string }> = {
  confirmed: { tone: "emerald", label: "Confirmed by human" },
  agent_inferred: { tone: "sky", label: "Agent inference" },
  unverified: { tone: "amber", label: "Unverified" },
};
export function MemoryStatusBadge({ status }: { status: MemoryItem["status"] }) {
  return <Badge tone={MEM[status].tone}>{MEM[status].label}</Badge>;
}

export const PRIORITY_TONE: Record<string, Tone> = { high: "red", medium: "amber", low: "zinc" };

export function SimulatedBadge() {
  return (
    <Badge tone="violet" className="uppercase tracking-wide">
      Simulated
    </Badge>
  );
}
