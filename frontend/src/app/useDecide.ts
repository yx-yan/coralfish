import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, p } from "@/lib/api";

/** Approve or reject an approval; refreshes what shows it. */
export function useDecide(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approve" | "reject" }) =>
      api.post(p(pid, `/approvals/${id}/decision`), { decision, note: "" }),
    onSettled: () => {
      for (const k of ["canvas", "worklog", "agent-status", "approvals"])
        qc.invalidateQueries({ queryKey: [k, pid] });
    },
  });
}
