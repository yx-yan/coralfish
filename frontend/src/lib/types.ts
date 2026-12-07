export type Limits = {
  max_iterations: number;
  max_tokens: number;
  max_cost_usd: number;
  timeout_s: number;
  retry_limit: number;
  max_revisions: number;
  /** Automatic rework rounds after a "revise" review, before the human decides; 0 turns it off. */
  max_review_rounds: number;
  /** Autopilot (ADR 0012): automatic re-plans after a failed completion check; 0 turns it off. */
  autopilot_rounds: number;
  max_parallel_tasks: number;
  /** Active agents, manager included; Manager proposals must fit (ADR 0010). */
  team_max: number;
  /** Create Manager proposals that pass every check without asking. Off by default. */
  auto_staffing: boolean;
};

export type Mode = "subscription" | "manual" | "mock" | "live" | "local";
export type CliId = "claude_code" | "codex_cli" | "antigravity_cli" | "gemini_cli" | "manual";

export type ProjectFolder = {
  path: string;
  /** The path with the home folder shown as ~. */
  display: string;
  /** "own": <projects dir>/<slug>; "repo": <repo>/research/<slug>; "folder": an existing folder,
   * worked on in place (ADR 0011). */
  placement: "own" | "repo" | "folder";
  slug: string | null;
  exists: boolean;
};

export type Project = {
  id: string;
  name: string;
  description: string;
  mode: Mode;
  live_acknowledged: boolean;
  limits: Limits;
  /** Absolute path of the local git repository attached read-only, or null. */
  repo_path: string | null;
  /** Where the project's files live (ADR 0009). */
  folder: ProjectFolder;
  /** Permission ceiling set by the human (ADR 0008), with defaults filled in. */
  permissions: Record<string, CeilingEntry>;
  /** How coding tasks run code from the repository. */
  repo_settings: {
    python?: string;
    prefixes?: string[];
    version?: string;
    pythonpath?: string[];
    test_commands?: Record<string, string[]>;
    data_dirs?: string[];
    experiment_commands?: Record<string, string[]>;
    experiment_limits?: { wall_min: number; mem_gb: number };
  };
  created_at: string;
  updated_at: string;
};

export type RepoEntry = { path: string; type: "file" | "dir"; size: number };

export type CodeResult = {
  worktree: string;
  branch: string;
  base: string;
  commit?: string | null;
  files?: string[];
  rejected?: { path: string; reason: string }[];
  tests?: { command: string; status: string; exit_code?: number | null; log_tail?: string }[];
  diffstat?: string;
};

export type PermissionLevel = "off" | "ask" | "delegate";
export type CeilingEntry = { level: PermissionLevel; scope: string[] };
export type Capability = {
  name: string;
  label: string;
  available: boolean;
  levels: PermissionLevel[];
  default: CeilingEntry;
};
export type Grant = {
  capability: string;
  scope: string[];
  status: "granted" | "pending" | "refused";
  source: "default" | "manager" | "human";
  reason?: string;
  decision?: string;
  note?: string;
};

export type Agent = {
  id: string;
  handle: string;
  name: string;
  role: "manager" | "researcher" | "reviewer" | "custom";
  title: string;
  description: string;
  system_prompt: string;
  cli: CliId;
  cli_model: string | null;
  provider: string;
  model: string;
  tools: string[];
  max_output_tokens: number;
  reasoning_effort: "low" | "high" | "max" | null;
  color: string;
  enabled: boolean;
  position: number;
  status: "idle" | "working";
  /** Set when archived: kept for history, hidden from the team. */
  archived_at: string | null;
  /** Staffed by the Manager for one workflow (ADR 0010); archived when it ends unless kept. */
  temporary: boolean;
  workflow_id: string | null;
  kept_at: string | null;
};

/** An agent the Manager proposes, as checked by the platform (ADR 0010). */
export type ProposedAgent = {
  name: string;
  handle: string;
  role: "researcher" | "reviewer" | "custom";
  cli: CliId;
  model: string | null;
  reason: string;
};

export type WorkflowStatus =
  | "running"
  | "waiting_approval"
  | "waiting_job"
  | "waiting_input"
  | "paused"
  | "completed"
  | "failed"
  | "cancelled";

export type Workflow = {
  id: string;
  goal: string;
  input_files: string[];
  status: WorkflowStatus;
  phase: string;
  revision: number;
  feedback: string | null;
  /** Autopilot completion criteria given with the goal, or null. */
  done_when: string | null;
  /** Times autopilot re-planned this workflow by itself. */
  autopilot_round: number;
  limits: Limits;
  iterations: number;
  tokens_in: number | null;
  tokens_out: number | null;
  cost_usd: number | null;
  active_seconds: number;
  error: string | null;
  decision_summary: string | null;
  report_path: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
};

export type TaskStatus =
  | "backlog"
  | "pending"
  | "in_progress"
  | "waiting_approval"
  | "waiting_job"
  | "blocked"
  | "completed"
  | "failed"
  | "cancelled";

export type ToolCall = {
  tool: string;
  args: { path?: string; content?: string };
  reason: string;
  state: "proposed" | "executed" | "denied" | "failed" | "awaiting_approval" | "rejected";
  result?: string;
  error?: string;
  approval_id?: string;
};

export type Task = {
  id: string;
  workflow_id: string | null;
  key: string;
  revision: number;
  title: string;
  description: string;
  assignee_id: string | null;
  status: TaskStatus;
  priority: "low" | "medium" | "high";
  depends_on: string[];
  acceptance_criteria: string[];
  input: Record<string, unknown>;
  output: string | null;
  output_data: {
    summary?: string;
    findings?: { title: string; content: string; verification: string }[];
    open_questions?: string[];
    tool_calls?: ToolCall[];
    code?: CodeResult;
  };
  feedback: string | null;
  grants: Grant[] | null;
  attempts: number;
  error: string | null;
  created_at: string;
  updated_at: string;
  logs?: ActivityEvent[];
};

export type Approval = {
  id: string;
  workflow_id: string | null;
  task_id: string | null;
  agent_id: string | null;
  kind: "decision" | "tool" | "grant" | "job" | "staffing";
  title: string;
  proposed_action: string;
  reason: string;
  alternatives: string[];
  expected_outcome: string;
  risk: string;
  risk_level: "low" | "medium" | "high";
  estimated_cost: string | null;
  payload: { tool?: string; args?: { path?: string }; preview?: string };
  status: "pending" | "approved" | "rejected" | "changes_requested" | "cancelled";
  decision_note: string | null;
  decided_at: string | null;
  created_at: string;
};

export type Message = {
  id: string;
  workflow_id: string | null;
  task_id: string | null;
  author_type: "user" | "agent" | "system";
  agent_id: string | null;
  kind: string;
  content: string;
  data: Record<string, unknown>;
  status: "streaming" | "complete" | "error" | "stopped";
  simulated: boolean;
  /** "team" or the id of the agent this direct conversation is with. */
  thread: string;
  created_at: string;
};

/** GET /agents/status: level 1 and 2 of an agent's status (docs/redesign-v2.md 6.3). */
export type AgentStatus = {
  id: string;
  status: "idle" | "working" | "needs";
  /** What it does now, or what waits for the human. */
  now: string | null;
  /** Its tasks in the latest workflow, in order. */
  segments: ("done" | "live" | "todo" | "stopped")[];
  last: { text: string; at: string } | null;
  /** Ref of the canvas card it works on (its cursor), or null when idle. */
  focus: string | null;
};

/** One step of an agent's work log (GET /agents/{aid}/worklog). */
export type WorkStep = {
  id: string;
  at: string | null;
  kind: "plan" | "write" | "read" | "review" | "code" | "test" | "run" | "ask" | "work" | "todo" | "error";
  title: string;
  status: "done" | "live" | "needs" | "todo" | "stopped";
  meta: string;
  detail:
    | { type: "markdown"; text: string }
    | { type: "text"; text: string }
    | { type: "files"; paths: string[] }
    | { type: "file"; path: string; exists: boolean; preview?: string; truncated?: boolean }
    | { type: "diff"; task_id: string }
    | { type: "tests"; results: { command: string; status: string; duration_s?: number }[] }
    | {
        type: "job";
        status: string;
        exit_code: number | null;
        duration_s: number | null;
        log_tail: string;
        error: string | null;
      }
    | { type: "approval"; approval_id: string; status: string; action: string; reason: string; risk: string }
    | null;
};
export type Worklog = {
  workflows: { id: string; goal: string; status: WorkflowStatus; at: string }[];
  workflow: { id: string; goal: string; status: WorkflowStatus } | null;
  steps: WorkStep[];
};

export type CanvasKind =
  "goal" | "task" | "file" | "paper" | "note" | "code" | "run" | "approval" | "board" | "sticky";
export type CanvasCard = {
  kind: CanvasKind;
  board: string;
  x: number;
  y: number;
  w: number;
  h: number;
  ref?: string;
  author?: string;
};
export type CanvasDoc = {
  v: 1;
  boards: Record<string, { title: string; parent?: string }>;
  cards: Record<string, CanvasCard>;
  edges: { from: string; to: string; style?: "dashed" }[];
  hidden: string[];
};
/** What a card's ref shows now; `missing` when it no longer resolves. */
export type CardView = { missing?: true } & Record<string, unknown>;
export type CanvasState = {
  version: string;
  error: string | null;
  canvas: CanvasDoc;
  views: Record<string, CardView>;
};

export type MemoryItem = {
  id: string;
  kind: string;
  title: string;
  content: string;
  status: "confirmed" | "agent_inferred" | "unverified";
  source: string;
  workflow_id: string | null;
  task_id: string | null;
  created_at: string;
  updated_at: string;
};

export type ActivityEvent = {
  id: number;
  workflow_id: string | null;
  task_id: string | null;
  actor: string;
  type: string;
  summary: string;
  data: Record<string, unknown>;
  created_at: string;
};

export type FileEntry = { path: string; type: "file" | "dir"; size: number; modified: string };

export type Dashboard = {
  current_goal: string | null;
  workflows: Workflow[];
  task_counts: Partial<Record<TaskStatus, number>>;
  pending_approvals: number;
  reports: string[];
  usage: {
    calls: number;
    simulated_calls: number;
    failed_calls: number;
    tokens_in: number | null;
    tokens_out: number | null;
    cost_usd: number | null;
    by_provider: { provider: string; calls: number; failed: number }[];
  };
};

export type ProviderStatus = { id: string; label: string; configured: boolean };

export type ManualRequest = {
  id: string;
  workflow_id: string | null;
  task_id: string | null;
  agent_id: string | null;
  purpose: string;
  target: string;
  reason: string;
  prompt: string;
  status: "pending" | "answered" | "consumed" | "invalid" | "cancelled";
  reply: string | null;
  error: string | null;
  message_id: string | null;
  created_at: string;
  updated_at: string;
};

export type QuotaWindow = { utilization: number | null; resets_at: number | null; status: string | null };

export type GatewayAdapter = {
  id: Exclude<CliId, "manual">;
  label: string;
  web_app: string;
  installed: boolean;
  path: string | null;
  version: string | null;
  auth: {
    logged_in: boolean | null;
    method: string | null;
    billing: "subscription" | "api" | "unknown";
    detail: string;
  };
  compliance: {
    verdict: "allowed" | "unconfirmed" | "not_allowed";
    summary: string;
    sources: string[];
    checked_on: string;
  };
  probe: { ok: boolean; at: number; version: string | null; detail: string } | null;
  quota: {
    status: string | null;
    resets_at: number | null;
    window: string | null;
    overage_status: string | null;
    using_overage: boolean | null;
    windows: Record<string, QuotaWindow>;
    recorded_at: number | null;
  } | null;
  billing_confirmed: boolean;
  extra_usage_acknowledged: boolean;
  enabled: boolean;
  reason: string;
};

export type GatewayStatus = {
  deployment: "personal" | "shared";
  adapters: GatewayAdapter[];
  sessions: {
    active: {
      adapter: string;
      pid: number;
      model: string | null;
      session_id: string | null;
      started: number;
    }[];
    recent: {
      adapter: string;
      ok: boolean;
      seconds: number;
      session_id: string | null;
      error: string | null;
      finished: number;
    }[];
  };
};

export type AppSettings = {
  modes: { id: Mode; label: string; available: boolean }[];
  allow_paid_api: boolean;
  deployment: "personal" | "shared";
  cli_choices: CliId[];
  /** Models offered per CLI (config/cli_models.json); any other id that passes the format check works too. */
  cli_models: Record<CliId, { id: string; label: string }[]>;
  providers: ProviderStatus[];
  tools: { name: string; description: string; risk: string }[];
  capabilities: Capability[];
  jobs: { available: boolean; reason: string };
  shell_enabled: boolean;
  default_limits: Limits;
  memory_kinds: string[];
  memory_statuses: string[];
  /** Where new projects get their own folder, with the home folder as ~. */
  projects_dir: string;
  default_team: { name: string; role: Agent["role"] }[];
};

/** GET /api/projects/overview: one line per project for the Projects home. */
export type ProjectOverview = {
  id: string;
  needs_you: number;
  needs_agent_position: number | null;
  needs_agent_color: string | null;
  agents?: { id: string; name: string; position: number; color: string; status: string }[];
  workflow: { status: WorkflowStatus; at: string; has_report: boolean } | null;
  /** Root-board cards of canvas.json: layout only. */
  canvas: { x: number; y: number; w: number; h: number; kind: string }[];
};

export type FolderPreview =
  | { ok: true; slug: string | null; path: string; display: string; git?: boolean }
  | { ok: false; error: string };

export type Branch = {
  task_id: string;
  task_key: string;
  task_title: string;
  task_status: TaskStatus;
  workflow_id: string;
  workflow_goal: string;
  workflow_status: WorkflowStatus;
  assignee_id: string | null;
  branch: string;
  base: string | null;
  commit: string | null;
  files: string[];
  rejected: { path: string; reason: string }[];
  diffstat: string | null;
  tests: { command: string; status: string; exit_code?: number | null; log_tail?: string }[];
  present: boolean;
  removed: boolean;
  /** An in-place project (ADR 0011): checked changes were written straight into the folder. */
  in_place?: boolean;
  applied?: string[];
  conflicts?: { path: string; reason: string }[];
  created_at: string;
};

export type JobStatus =
  | "awaiting_approval"
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "timeout"
  | "memory"
  | "cancelled"
  | "error"
  | "rejected"
  | "interrupted";

export type Job = {
  id: string;
  workflow_id: string | null;
  task_id: string | null;
  agent_id: string | null;
  kind: string;
  round: number;
  command: string;
  args: Record<string, unknown>;
  argv: string[];
  reason: string;
  branch: string | null;
  limits: { wall_s?: number; mem_mb?: number };
  status: JobStatus;
  approval_id: string | null;
  exit_code: number | null;
  duration_s: number | null;
  peak_mem_mb: number | null;
  log_tail: string | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};
