import { type ReactNode, useState } from "react";
import { ApprovalCard } from "@/components/ApprovalCard";
import { useAgents, useApprovals, useTasks } from "@/lib/queries";
import { Button } from "@/ui/Button";
import { CloseIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";

/** The whole approval (docs/redesign-v2.md 4: "ApprovalCard logic reused"): proposed action, reason,
 * risk, cost, file content, a decision note and Request changes, which the compact card has no room for. */
export function ApprovalSheet({
  pid,
  id,
  open,
  onClose,
}: {
  pid: string;
  id: string;
  open: boolean;
  onClose: () => void;
}) {
  const { data: approvals } = useApprovals(pid);
  const { data: agents } = useAgents(pid);
  const { data: tasks } = useTasks(pid);
  const a = approvals?.find((x) => x.id === id);
  return (
    <Sheet open={open} onClose={onClose} label="Approval" className="max-w-[760px]">
      <div className="relative max-h-[84vh] overflow-y-auto p-5 pt-14 sm:p-7 sm:pt-14">
        <Button
          variant="ghost"
          size="icon"
          className="absolute top-2 right-2"
          aria-label="Close"
          onClick={onClose}
        >
          <CloseIcon />
        </Button>
        {a ? (
          <ApprovalCard
            pid={pid}
            approval={a}
            agent={agents?.find((x) => x.id === a.agent_id)}
            task={tasks?.find((t) => t.id === a.task_id)}
          />
        ) : (
          <p className="text-sm text-ros-muted">Loading…</p>
        )}
      </div>
    </Sheet>
  );
}

/** A trigger that opens the approval sheet. It sits inside canvas cards: pointer events from the sheet
 * (a portal, but still a React child) must not reach the card's drag or the canvas pan. */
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
      <ApprovalSheet pid={pid} id={id} open={open} onClose={() => setOpen(false)} />
    </span>
  );
}
