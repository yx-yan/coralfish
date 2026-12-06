import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, p } from "@/lib/api";

/** Approve or reject an approval; refreshes what shows it. */
export function useDecide(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      decision,
      selection,
    }: {
      id: string;
      decision: "approve" | "reject";
      /** Staffing approvals: the proposed handles to add (omitted = all). */
      selection?: string[];
    }) => api.post(p(pid, `/approvals/${id}/decision`), { decision, note: "", selection }),
    onSettled: () => {
      for (const k of ["canvas", "worklog", "agent-status", "approvals", "agents"])
        qc.invalidateQueries({ queryKey: [k, pid] });
    },
  });
}
