import { AlertTriangle, Info } from "lucide-react";
import { Link } from "react-router";
import { useProject } from "@/lib/project";
import type { Agent, Message, Mode } from "@/lib/types";
import { clock, cn } from "@/lib/utils";
import { AgentAvatar, answeredBy, HumanAvatar } from "./agent";
import { Markdown } from "./Markdown";
import { SimulatedBadge } from "./status";
import { Badge } from "./ui/badge";

const KIND_LABEL: Record<string, string> = {
  plan: "Plan",
  task_output: "Task output",
  read_request: "Read request",
  experiment_request: "Experiment request",
  review: "Peer review",
  proposal: "Proposal",
  report: "Report",
  goal: "Goal",
};

function VendorBadge({ data, agent, mode }: { data: Message["data"]; agent: Agent; mode: Mode | undefined }) {
  const a = answeredBy(data, agent, mode);
  return (
    <Badge tone={a.tone} className="font-normal">
      <span title={a.title} data-testid="vendor-badge">
        {a.label}
      </span>
    </Badge>
  );
}

export function MessageItem({
  m,
  agent,
  taskKey,
  pid,
}: {
  m: Message;
  agent?: Agent;
  taskKey?: string;
  pid: string;
}) {
  const mode = useProject()?.mode;
  if (m.author_type === "system") {
    const warn = /approval needed|failed|paused|manual inbox/i.test(m.content);
    return (
      <div className="flex items-start gap-2 px-4 py-1.5 sm:px-6" data-testid="system-message">
        {warn ? (
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
        ) : (
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-400" />
        )}
        <div className="text-xs text-zinc-500">
          <Markdown className="prose-p:my-0 text-xs">{m.content}</Markdown>
          {/approval needed/i.test(m.content) && (
            <Link
              to={`/p/${pid}/approvals`}
              className="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              Review in Approval Center →
            </Link>
          )}
        </div>
        <span className="ml-auto shrink-0 text-[10px] text-zinc-400">{clock(m.created_at)}</span>
      </div>
    );
  }
  const user = m.author_type === "user";
  const streaming = m.status === "streaming";
  return (
    <div
      className={cn(
        "group flex gap-3 px-4 py-3 sm:px-6",
        m.kind === "proposal" && "bg-indigo-50/40 dark:bg-indigo-500/5",
      )}
      data-testid="message"
      data-kind={m.kind}
    >
      {user ? <HumanAvatar /> : <AgentAvatar agent={agent} />}
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-semibold">{user ? "You" : (agent?.name ?? "Agent")}</span>
          {agent && !user && <span className="text-xs text-zinc-500">@{agent.handle}</span>}
          {agent && !user && !m.simulated && <VendorBadge data={m.data} agent={agent} mode={mode} />}
          {KIND_LABEL[m.kind] && (
            <Badge tone={m.kind === "proposal" ? "indigo" : m.kind === "goal" ? "amber" : "zinc"}>
              {KIND_LABEL[m.kind]}
              {taskKey ? ` · ${taskKey}` : ""}
            </Badge>
          )}
          {m.simulated && <SimulatedBadge />}
          {m.status === "error" && <Badge tone="red">Error</Badge>}
          {m.status === "stopped" && <Badge tone="zinc">Stopped</Badge>}
          <span className="text-[11px] text-zinc-400">{clock(m.created_at)}</span>
        </div>
        <div className={cn("mt-1", streaming && "cursor-blink")}>
          {m.content ? (
            <Markdown>{m.content}</Markdown>
          ) : (
            streaming && <span className="text-xs text-zinc-400">thinking…</span>
          )}
        </div>
        {Array.isArray(m.data.files) && m.data.files.length > 0 && (
          <div className="mt-1 flex flex-wrap gap-1">
            {(m.data.files as string[]).map((f) => (
              <Badge key={f} tone="sky">
                {f}
              </Badge>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
