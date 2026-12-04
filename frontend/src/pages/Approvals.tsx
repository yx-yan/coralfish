import { useState } from "react";
import { ApprovalCard } from "@/components/ApprovalCard";
import { Empty, PageHeader } from "@/components/ui/page";
import { useAgentMap, usePid } from "@/lib/project";
import { useApprovals, useTasks } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function ApprovalsPage() {
  const pid = usePid();
  const { data: approvals } = useApprovals(pid);
  const { data: tasks } = useTasks(pid);
  const agents = useAgentMap(pid);
  const [tab, setTab] = useState<"pending" | "resolved">("pending");
  const list = (approvals ?? []).filter((a) =>
    tab === "pending" ? a.status === "pending" : a.status !== "pending",
  );
  const taskById = Object.fromEntries((tasks ?? []).map((t) => [t.id, t]));
  const pendingCount = (approvals ?? []).filter((a) => a.status === "pending").length;

  return (
    <div className="h-full overflow-y-auto">
      <PageHeader
        title="Approval Center"
        description="Workflows pause here. The backend refuses gated actions until you decide; prompts cannot bypass this."
      />
      <div className="mx-auto max-w-3xl space-y-3 p-4 sm:p-6">
        <div className="flex gap-1 text-sm" role="tablist">
          {(["pending", "resolved"] as const).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={cn(
                "rounded-md px-3 py-1.5",
                tab === t
                  ? "bg-zinc-200/70 font-medium dark:bg-zinc-800"
                  : "text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100",
              )}
            >
              {t === "pending" ? `Pending (${pendingCount})` : "History"}
            </button>
          ))}
        </div>
        {list.length === 0 && (
          <Empty>{tab === "pending" ? "Nothing is waiting for your decision." : "No decisions yet."}</Empty>
        )}
        {list.map((a) => (
          <ApprovalCard
            key={a.id}
            pid={pid}
            approval={a}
            agent={a.agent_id ? agents[a.agent_id] : undefined}
            task={a.task_id ? taskById[a.task_id] : undefined}
          />
        ))}
      </div>
    </div>
  );
}
