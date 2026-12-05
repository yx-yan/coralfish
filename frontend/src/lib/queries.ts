import { useQuery } from "@tanstack/react-query";
import { api, p } from "./api";
import type {
  ActivityEvent,
  Agent,
  AppSettings,
  AgentStatus,
  CanvasState,
  Worklog,
  Approval,
  Branch,
  Dashboard,
  FileEntry,
  GatewayStatus,
  Job,
  ManualRequest,
  MemoryItem,
  Message,
  Project,
  ProjectOverview,
  Task,
  Workflow,
} from "./types";

export const keys = {
  projects: ["projects"] as const,
  settings: ["settings"] as const,
  of: (pid: string, what: string, extra: unknown = null) => [what, pid, extra] as const,
};

export const useProjects = () =>
  useQuery({ queryKey: keys.projects, queryFn: () => api.get<Project[]>("/api/projects") });
// No project-scoped SSE stream covers every project, so the Projects home polls.
export const useOverview = () =>
  useQuery({
    queryKey: ["projects-overview"],
    queryFn: () => api.get<ProjectOverview[]>("/api/projects/overview"),
    refetchInterval: 5000,
  });
export const useSettings = () =>
  useQuery({ queryKey: keys.settings, queryFn: () => api.get<AppSettings>("/api/settings") });

const scoped =
  <T>(what: string, path: string) =>
  (pid: string) =>
    useQuery({ queryKey: keys.of(pid, what), queryFn: () => api.get<T>(p(pid, path)), enabled: !!pid });

export const useAgents = scoped<Agent[]>("agents", "/agents");
export const useMessages = scoped<Message[]>("messages", "/messages");
export const useAgentStatus = scoped<AgentStatus[]>("agent-status", "/agents/status");
export const useCanvas = scoped<CanvasState>("canvas", "/canvas");
export const useWorklog = (pid: string, aid: string, wid: string | null) =>
  useQuery({
    queryKey: ["worklog", pid, { aid, wid }],
    queryFn: () =>
      api.get<Worklog>(
        p(pid, `/agents/${aid}/worklog${wid ? `?workflow_id=${encodeURIComponent(wid)}` : ""}`),
      ),
    enabled: !!pid && !!aid,
  });
export const useWorkflows = scoped<Workflow[]>("workflows", "/workflows");
export const useTasks = scoped<Task[]>("tasks", "/tasks");
export const useApprovals = scoped<Approval[]>("approvals", "/approvals");
export const useFiles = scoped<FileEntry[]>("files", "/files");
export const useActivity = scoped<ActivityEvent[]>("activity", "/activity");
export const useDashboard = scoped<Dashboard>("dashboard", "/dashboard");
export const useManual = scoped<ManualRequest[]>("manual", "/manual");
export const useBranches = scoped<Branch[]>("branches", "/branches");
export const useJobs = (pid: string) =>
  useQuery({
    queryKey: keys.of(pid, "jobs"),
    queryFn: () => api.get<Job[]>(p(pid, "/jobs")),
    enabled: !!pid,
    // A running job's log grows without events; poll while one runs.
    refetchInterval: (q) => (q.state.data?.some((j) => j.status === "running") ? 3000 : false),
  });

export const useGateway = () =>
  useQuery({
    queryKey: ["gateway"],
    queryFn: () => api.get<GatewayStatus>("/api/gateway"),
    refetchInterval: 15000,
  });

export const useMemory = (pid: string, q: string, kind: string) =>
  useQuery({
    queryKey: keys.of(pid, "memory", { q, kind }),
    queryFn: () =>
      api.get<MemoryItem[]>(p(pid, `/memory?q=${encodeURIComponent(q)}${kind ? `&kind=${kind}` : ""}`)),
  });

export const useTask = (pid: string, tid: string | null) =>
  useQuery({
    queryKey: keys.of(pid, "tasks", tid),
    queryFn: () => api.get<Task>(p(pid, `/tasks/${tid}`)),
    enabled: !!tid,
  });
