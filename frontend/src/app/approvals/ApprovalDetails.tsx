import { type ReactNode, useState } from "react";
import { ApprovalCard } from "@/components/ApprovalCard";
import { useAgents, useApprovals, useTasks } from "@/lib/queries";
import { Sheet } from "@/ui/Sheet";

function ApprovalSheetBody({ pid, id }: { pid: string; id: string }) {
  const { data: approvals } = useApprovals(pid);
  const { data: agents } = useAgents(pid);
  const { data: tasks } = useTasks(pid);
  const a = approvals?.find((x) => x.id === id);
  return a ? (
    <ApprovalCard
      pid={pid}
      approval={a}
      agent={agents?.find((x) => x.id === a.agent_id)}
      task={tasks?.find((t) => t.id === a.task_id)}
    />
  ) : (
    <p className="text-sm text-ros-muted">Loading…</p>
  );
}

/** A trigger that opens the approval sheet. Mounted queries only run while the sheet is open. */
export function ApprovalDetails({
  pid,
  id,
  className,
  children,
}: {
  pid: string;
  id: string;
  className?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <span data-nodrag onPointerDown={(e) => e.stopPropagation()} className="contents">
      <button type="button" className={className} onClick={() => setOpen(true)}>
        {children}
      </button>
      <Sheet open={open} onClose={() => setOpen(false)} label="Approval" title="" className="max-w-[760px]">
        {open && <ApprovalSheetBody pid={pid} id={id} />}
      </Sheet>
    </span>
  );
}
