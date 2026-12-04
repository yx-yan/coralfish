import { useMemo } from "react";
import { useParams } from "react-router";
import { useAgents, useProjects } from "./queries";
import type { Agent } from "./types";

export function usePid(): string {
  return useParams().pid ?? "";
}

export function useProject() {
  const pid = usePid();
  const { data } = useProjects();
  return data?.find((x) => x.id === pid);
}

export function useAgentMap(pid: string): Record<string, Agent> {
  const { data } = useAgents(pid);
  return useMemo(() => Object.fromEntries((data ?? []).map((a) => [a.id, a])), [data]);
}
