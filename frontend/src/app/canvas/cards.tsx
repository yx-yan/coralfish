import { useState } from "react";
import { CLI_LABEL } from "@/components/agent";
import { agentLook, toneColor } from "@/lib/agentLook";
import type { Agent, CanvasCard, CardView, ProposedAgent } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AgentMark } from "@/ui/AgentMark";
import { ApprovalDetails } from "../approvals/ApprovalDetails";
import { useDecide } from "../useDecide";
import { WorkflowControls } from "../WorkflowControls";
import { workflowPhrase } from "../workflowPhrase";
import { Button } from "@/ui/Button";
import { FolderIcon } from "@/ui/icons";

const s = (v: unknown) => (typeof v === "string" ? v : "");
/** A file preview without Markdown marks (headings, emphasis, code fences). */
const plain = (text: string) =>
  text
    .split("\n")
    .filter((l) => !l.trim().startsWith("```"))
    .map((l) => l.replace(/^\s*#{1,6}\s+/, "").replace(/(\*\*|__|\*|`)/g, ""))
    .join("\n")
    .trim();

const TASK_STATUS: Record<string, string> = {
  completed: "Done",
  in_progress: "Working",
  waiting_approval: "Waiting for you",
  waiting_job: "Running",
  failed: "Failed",
  cancelled: "Stopped",
  blocked: "Blocked",
};

function Author({ agent }: { agent: Agent | undefined }) {
  if (!agent) return null;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-ros-muted">
      <AgentMark {...agentLook(agent.position, agent.color)} size={13} />
      {agent.name}
    </span>
  );
}

/** ADR 0010: the Manager proposes agents; the human ticks the ones to add. */
function StaffingBody({
  pid,
  v,
  agent,
  onAsk,
}: {
  pid: string;
  v: CardView;
  agent: Agent | undefined;
  onAsk: (agentId: string) => void;
}) {
  const decide = useDecide(pid);
  const proposals = (Array.isArray(v.proposals) ? v.proposals : []) as ProposedAgent[];
  const [picked, setPicked] = useState<string[]>(() => proposals.map((p) => p.handle));
  const pending = v.status === "pending";
  const added = Array.isArray(v.selected) ? (v.selected as string[]) : [];
  return (
    <div className="flex h-full flex-col">
      <Author agent={agent} />
      <div className="mt-2 font-display text-[18px] leading-snug">{s(v.title)}</div>
      <ul className="mt-2 flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto" data-nodrag>
        {proposals.map((p) => {
          const on = pending ? picked.includes(p.handle) : added.includes(p.handle);
          return (
            <li key={p.handle}>
              <label
                data-testid="proposed-agent"
                className={cn(
                  "flex gap-2.5 rounded-lg px-1.5 py-1",
                  pending && "cursor-pointer hover:bg-ros-hover",
                  !pending && !on && "opacity-50",
                )}
              >
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4 shrink-0 accent-[var(--ros-ink)]"
                  checked={on}
                  disabled={!pending}
                  onChange={(e) =>
                    setPicked((x) => (e.target.checked ? [...x, p.handle] : x.filter((h) => h !== p.handle)))
                  }
                />
                <span className="min-w-0">
                  <span className="block truncate">
                    <span className="font-medium">{p.name}</span>{" "}
                    <span className="text-xs text-ros-muted">
                      {CLI_LABEL[p.cli] ?? p.cli}
                      {p.model ? ` · ${p.model}` : ""}
                    </span>
                  </span>
                  <span className="line-clamp-1 text-[12.5px] text-ros-muted">{p.reason}</span>
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      <DecisionBar
        pending={pending}
        busy={decide.isPending}
        approveLabel={`Add ${picked.length}`}
        approveDisabled={picked.length === 0}
        rejectLabel="Not now"
        doneLabel={
          v.status === "approved"
            ? `Added ${added.length}`
            : v.status === "rejected"
              ? "Not added"
              : String(v.status)
        }
        agent={agent}
        onApprove={() => decide.mutate({ id: s(v.id), decision: "approve", selection: picked })}
        onReject={() => decide.mutate({ id: s(v.id), decision: "reject" })}
        onAsk={onAsk}
        className="pt-2"
      />
    </div>
  );
}

function DecisionBar({
  pending,
  busy,
  approveLabel,
  approveDisabled,
  rejectLabel,
  doneLabel,
  agent,
  onApprove,
  onReject,
  onAsk,
  className,
}: {
  pending: boolean;
  busy: boolean;
  approveLabel: string;
  approveDisabled?: boolean;
  rejectLabel: string;
  doneLabel: string;
  agent: Agent | undefined;
  onApprove: () => void;
  onReject: () => void;
  onAsk: (agentId: string) => void;
  className?: string;
}) {
  return (
    <div className={cn("flex items-center gap-2", className)} data-nodrag>
      {pending ? (
        <>
          <Button variant="primary" size="sm" disabled={busy || approveDisabled} onClick={onApprove}>
            {approveLabel}
          </Button>
          {agent && (
            <Button size="sm" onClick={() => onAsk(agent.id)}>
              Ask
            </Button>
          )}
          <Button variant="ghost" size="sm" disabled={busy} onClick={onReject}>
            {rejectLabel}
          </Button>
        </>
      ) : (
        <span className="text-[13px] text-ros-muted">{doneLabel}</span>
      )}
    </div>
  );
}

function ApprovalBody({
  pid,
  v,
  agent,
  onAsk,
}: {
  pid: string;
  v: CardView;
  agent: Agent | undefined;
  onAsk: (agentId: string) => void;
}) {
  const decide = useDecide(pid);
  const pending = v.status === "pending";
  return (
    <div className="flex h-full flex-col">
      <Author agent={agent} />
      <ApprovalDetails
        pid={pid}
        id={s(v.id)}
        className="mt-2 line-clamp-2 text-left font-display text-[18px] leading-snug break-words underline-offset-4 hover:underline"
      >
        {s(v.title)}
      </ApprovalDetails>
      {/* One line: a two-line title plus two lines here overflowed the card into the decision bar. */}
      <div className="mt-1 truncate text-[12.5px] text-ros-muted" title={plain(s(v.action))}>
        {plain(s(v.action))}
      </div>
      <DecisionBar
        pending={pending}
        busy={decide.isPending}
        approveLabel="Approve"
        rejectLabel="Reject"
        doneLabel={
          v.status === "approved" ? "Approved" : v.status === "rejected" ? "Rejected" : String(v.status)
        }
        agent={agent}
        onApprove={() => decide.mutate({ id: s(v.id), decision: "approve" })}
        onReject={() => decide.mutate({ id: s(v.id), decision: "reject" })}
        onAsk={onAsk}
        className="mt-auto pt-3"
      />
    </div>
  );
}

export function CardBody({
  pid,
  card,
  view,
  agents,
  onAsk,
  onOpenFile,
  onOpenRuns,
  onOpenBoard,
}: {
  pid: string;
  card: CanvasCard;
  view: CardView | undefined;
  agents: Record<string, Agent>;
  onAsk: (agentId: string) => void;
  onOpenFile: (path: string) => void;
  onOpenRuns: () => void;
  onOpenBoard: (board: string) => void;
}) {
  const v = view ?? {};
  if (v.missing) return <div className="text-[13px] text-ros-muted">Missing</div>;
  switch (card.kind) {
    case "goal":
      return (
        <div className="flex h-full flex-col">
          <div className="flex items-center text-xs text-ros-muted">
            Goal
            {s(v.status) && <span className="ml-auto">{workflowPhrase(s(v.status), s(v.phase))}</span>}
          </div>
          <div className="mt-1.5 line-clamp-2 font-display text-[20px] leading-snug">{s(v.title)}</div>
          {card.ref?.startsWith("workflow:") && s(v.status) && (
            <WorkflowControls
              pid={pid}
              wid={card.ref.slice("workflow:".length)}
              status={s(v.status)}
              className="-ml-3 mt-auto"
            />
          )}
        </div>
      );
    case "task": {
      const agent = agents[s(v.agent_id)];
      const status = s(v.status);
      return (
        <>
          <div className="flex items-center gap-2">
            <Author agent={agent} />
            <span
              className={cn(
                "ml-auto text-xs",
                status === "waiting_approval" ? "font-medium" : "text-ros-muted",
              )}
              style={
                status === "waiting_approval" && agent
                  ? { color: toneColor(agentLook(agent.position, agent.color).tone) }
                  : undefined
              }
            >
              {TASK_STATUS[status] ?? "To do"}
            </span>
          </div>
          <div className="mt-2 line-clamp-2 font-medium leading-snug">
            <span className="mr-1.5 font-code text-xs text-ros-muted">{s(v.key)}</span>
            {s(v.title)}
          </div>
          {s(v.summary) && (
            <div className="mt-1 line-clamp-2 text-[12.5px] text-ros-muted">{s(v.summary)}</div>
          )}
        </>
      );
    }
    case "file":
      return (
        <div className="flex h-full flex-col">
          <div className="flex items-center gap-1.5 font-code text-[12.5px]">
            <FolderIcon size={13} className="shrink-0 text-ros-muted" />
            <span className="truncate" title={s(v.path)}>
              {s(v.name)}
            </span>
            <button
              type="button"
              data-nodrag
              onClick={() => onOpenFile(s(v.path))}
              className="ml-auto shrink-0 text-xs text-ros-muted hover:text-ros-ink"
            >
              Open
            </button>
          </div>
          {s(v.preview) && (
            <div className="mt-2 min-h-0 flex-1 overflow-hidden font-display text-[13.5px] leading-relaxed whitespace-pre-wrap text-ros-ink/85">
              {plain(s(v.preview))}
            </div>
          )}
        </div>
      );
    case "approval":
      if (v.kind === "staffing")
        return <StaffingBody pid={pid} v={v} agent={agents[s(v.agent_id)]} onAsk={onAsk} />;
      return <ApprovalBody pid={pid} v={v} agent={agents[s(v.agent_id)]} onAsk={onAsk} />;
    case "run": {
      const running = v.status === "running" || v.status === "queued";
      return (
        <>
          <Author agent={agents[s(v.agent_id)]} />
          <div className="mt-2 flex items-center gap-2 font-medium">
            {running && (
              <svg viewBox="0 0 30 30" width="14" height="14" className="ros-spin" aria-hidden="true">
                <circle
                  cx="15"
                  cy="15"
                  r="11"
                  style={{ fill: "none", stroke: "currentColor", strokeWidth: 3, strokeDasharray: "22 60" }}
                />
              </svg>
            )}
            <span className="font-code text-[13px]">{s(v.command)}</span>
          </div>
          <div className="mt-1 flex items-center text-[12.5px] text-ros-muted">
            {s(v.status)}
            <button
              type="button"
              data-nodrag
              onClick={onOpenRuns}
              className="ml-auto shrink-0 text-xs hover:text-ros-ink"
            >
              Open
            </button>
          </div>
        </>
      );
    }
    case "board":
      return (
        <button
          type="button"
          data-nodrag
          onClick={() => card.ref && onOpenBoard(card.ref.slice(6))}
          className="flex h-full w-full flex-col text-left"
        >
          <div className="grid flex-1 grid-cols-3 gap-1.5" aria-hidden="true">
            {Array.from({ length: 6 }, (_, i) => (
              <span
                key={i}
                className={cn(
                  "rounded-md",
                  i < Number(v.count ?? 0) ? "bg-ros-soft" : "border border-dashed border-ros-line",
                )}
              />
            ))}
          </div>
          <div className="mt-2.5 flex items-center gap-2">
            <span className="font-medium">{s(v.title)}</span>
            <span className="ml-auto text-xs text-ros-muted">Board · {Number(v.count ?? 0)}</span>
          </div>
        </button>
      );
    default:
      return <div className="text-[13px] text-ros-muted">{card.kind}</div>;
  }
}
