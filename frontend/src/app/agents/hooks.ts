import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, p } from "@/lib/api";
import { useGateway } from "@/lib/queries";
import type { Agent, CliId } from "@/lib/types";

/** Whether each CLI can run work now: enabled in the Agent Gateway (installed, signed in on a
 * subscription, allowed). Manual Chat always can. Unknown while the gateway status loads. */
export function useCliReady(enabled = true): Partial<Record<CliId, { ready: boolean; reason: string }>> {
  const { data } = useGateway(enabled);
  if (!data) return {};
  const out: Partial<Record<CliId, { ready: boolean; reason: string }>> = {
    manual: { ready: true, reason: "You relay the prompt" },
  };
  for (const a of data.adapters) out[a.id] = { ready: a.enabled, reason: a.enabled ? "Ready" : a.reason };
  return out;
}

export function usePatchAgent(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: Partial<Agent> }) =>
      api.patch<Agent>(p(pid, `/agents/${id}`), body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["agents", pid] });
      qc.invalidateQueries({ queryKey: ["agent-status", pid] });
    },
  });
}
