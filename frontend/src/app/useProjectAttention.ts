import { useApprovals, useManual } from "@/lib/queries";
import { useAttention, useDesktopAlerts } from "@/lib/attention";

/** What waits for the human in the tab title ("(2) Coralfish") and, when turned on, as a desktop alert. */
export function useProjectAttention(pid: string) {
  const alerts = useDesktopAlerts();
  const { data: approvals } = useApprovals(pid);
  const { data: manual } = useManual(pid);
  useAttention(
    approvals?.filter((a) => a.status === "pending").length ?? 0,
    manual?.filter((m) => m.status === "pending").length ?? 0,
    alerts.on,
  );
}
