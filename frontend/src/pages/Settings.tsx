import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleSlash } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { ErrorNote, PageHeader, Section } from "@/components/ui/page";
import { api, p } from "@/lib/api";
import { usePid, useProject } from "@/lib/project";
import { useSettings } from "@/lib/queries";
import { GatewayPanel } from "@/components/GatewayPanel";
import { PermissionsPanel } from "@/components/PermissionsPanel";
import type { Limits, Mode, Project } from "@/lib/types";
import { cn } from "@/lib/utils";

const LIMIT_LABELS: Record<Exclude<keyof Limits, "auto_staffing">, string> = {
  max_iterations: "Max model calls per workflow",
  max_tokens: "Max tokens per workflow",
  max_cost_usd: "Max estimated cost (USD)",
  timeout_s: "Execution timeout (seconds)",
  retry_limit: "Retries per failed call",
  max_revisions: "Max re-plans",
  max_parallel_tasks: "Tasks in parallel (different agents)",
  team_max: "Team size limit (agents the Manager may add count)",
};

const MODE_TEXT: Record<Mode, string> = {
  subscription: "Each agent runs on an official CLI under your own subscription login. No API key.",
  manual: "You copy prompts into the ChatGPT, Claude or Gemini web apps and import the answers.",
  mock: "Free and offline. Replies are labelled as simulated.",
  local: "Ollama on this machine. Planned for a later version.",
  live: "Optional extension, off by default: API keys, billed per token.",
};

export type SettingsSection =
  "mode" | "gateway" | "providers" | "repo" | "permissions" | "limits" | "security" | "project" | "new";

export function SettingsPage() {
  const project = useProject();
  const { data: settings } = useSettings();
  if (!project || !settings) return null;
  // Remount when the project changes so the form state starts from the saved values.
  return (
    <div className="h-full overflow-y-auto">
      <PageHeader title="Settings" />
      <div className="mx-auto max-w-3xl p-4 sm:p-6">
        <SettingsSections key={project.id} />
      </div>
    </div>
  );
}

/** The settings sections, all of them (the classic page) or some (a tab of the Project settings
 * sheet). The project comes from the route. */
export function SettingsSections({ only }: { only?: SettingsSection[] }) {
  const project = useProject();
  const { data: settings } = useSettings();
  if (!project || !settings) return null;
  return <SettingsForm key={project.id} only={only} />;
}

function shellQuote(arg: string): string {
  return /^[\w@%+=:,./{}-]+$/.test(arg) ? arg : `'${arg.replace(/'/g, `'"'"'`)}'`;
}

function parseCommands(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const i = line.indexOf(":");
    if (!line.trim()) continue;
    if (i < 0) out[line.trim()] = "";
    else out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

function SettingsForm({ only }: { only?: SettingsSection[] }) {
  const show = (x: SettingsSection) => !only || only.includes(x);
  const pid = usePid();
  const project = useProject();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { data: settings } = useSettings();
  const [name, setName] = useState(project?.name ?? "");
  const [limits, setLimits] = useState<Partial<Limits>>(project?.limits ?? {});
  const [ack, setAck] = useState(false);
  const [newProject, setNewProject] = useState({ name: "", description: "", context: "" });
  const [repoPath, setRepoPath] = useState(project?.repo_path ?? "");
  const [python, setPython] = useState(project?.repo_settings?.python ?? "");
  const [pythonpath, setPythonpath] = useState((project?.repo_settings?.pythonpath ?? []).join(", "));
  const [testCommands, setTestCommands] = useState(
    Object.entries(project?.repo_settings?.test_commands ?? {})
      .map(([name, argv]) => `${name}: ${argv.map(shellQuote).join(" ")}`)
      .join("\n"),
  );
  const [dataDirs, setDataDirs] = useState((project?.repo_settings?.data_dirs ?? []).join("\n"));
  const [experiments, setExperiments] = useState(
    Object.entries(project?.repo_settings?.experiment_commands ?? {})
      .map(([name, argv]) => `${name}: ${argv.map(shellQuote).join(" ")}`)
      .join("\n"),
  );
  const [wallMin, setWallMin] = useState(project?.repo_settings?.experiment_limits?.wall_min ?? 120);
  const [memGb, setMemGb] = useState(project?.repo_settings?.experiment_limits?.mem_gb ?? 8);
  const coding = useMutation({
    mutationFn: () =>
      api.patch<Project>(p(pid), {
        repo_python: python,
        repo_pythonpath: pythonpath
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        repo_test_commands: parseCommands(testCommands),
        repo_data_dirs: dataDirs
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        repo_experiment_commands: parseCommands(experiments),
        repo_experiment_limits: { wall_min: Number(wallMin), mem_gb: Number(memGb) },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
  const repo = useMutation({
    mutationFn: (path: string) => api.patch<Project>(p(pid), { repo_path: path }),
    onSuccess: (pr) => {
      setRepoPath(pr.repo_path ?? "");
      qc.invalidateQueries({ queryKey: ["projects"] });
      qc.invalidateQueries({ queryKey: ["agents", pid] });
    },
  });
  const patch = useMutation({
    mutationFn: (body: object) => api.patch<Project>(p(pid), body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
  const create = useMutation({
    mutationFn: () => api.post<Project>("/api/projects", newProject),
    onSuccess: (pr) => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      navigate(`/p/${pr.id}/chat`);
    },
  });
  if (!project || !settings) return null;
  const live = project.mode === "live";

  return (
    <div className="space-y-5">
      {show("mode") && (
        <Section title="Model mode">
          <div className="space-y-3 p-4 text-sm">
            <div className="grid gap-2 sm:grid-cols-2">
              {settings.modes.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  disabled={!m.available}
                  onClick={() => m.id !== "live" && patch.mutate({ mode: m.id })}
                  className={cn(
                    "rounded-lg border p-3 text-left disabled:cursor-not-allowed disabled:opacity-50",
                    project.mode === m.id
                      ? "border-indigo-500 ring-2 ring-indigo-500/20"
                      : "border-zinc-200 dark:border-zinc-800",
                  )}
                  aria-pressed={project.mode === m.id}
                >
                  <div className="font-medium">{m.label}</div>
                  <div className="mt-0.5 text-xs text-zinc-500">{MODE_TEXT[m.id]}</div>
                </button>
              ))}
            </div>
            {settings.allow_paid_api && !live && (
              <div className="rounded-md border border-sky-200 bg-sky-50 p-3 text-xs text-sky-900 dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-200">
                <p className="font-medium">Before switching to Paid API mode (optional)</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  <li>
                    Prompts, agent context, project memory and referenced files are sent to third-party cloud
                    model providers and leave this machine.
                  </li>
                  <li>
                    API usage is billed per token by each provider, separately from any chat subscription.
                  </li>
                </ul>
                <label className="mt-2 flex items-center gap-2">
                  <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> I
                  understand that content will be sent to cloud providers and billed per token.
                </label>
                <Button
                  className="mt-2"
                  size="sm"
                  variant="primary"
                  disabled={!ack}
                  onClick={() => patch.mutate({ mode: "live", acknowledge_cloud: true })}
                >
                  Switch to Paid API mode
                </Button>
              </div>
            )}
            <ErrorNote error={patch.error} />
          </div>
        </Section>
      )}

      {show("gateway") && <GatewayPanel />}

      {show("providers") && settings.allow_paid_api && (
        <Section title="Paid API providers (optional)">
          <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
            {settings.providers.map((pr) => (
              <li key={pr.id} className="flex items-center gap-2 px-4 py-2 text-sm">
                {pr.configured ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                ) : (
                  <CircleSlash className="h-4 w-4 text-zinc-400" />
                )}
                <span className="flex-1">{pr.label}</span>
                <Badge tone={pr.configured ? "emerald" : "zinc"}>
                  {pr.configured ? "Configured" : "No key"}
                </Badge>
              </li>
            ))}
          </ul>
          <p className="border-t border-zinc-200 px-4 py-2 text-xs text-zinc-500 dark:border-zinc-800">
            Keys are read from the server's <code>.env</code> file and are never sent to the browser.
          </p>
        </Section>
      )}

      {show("repo") && (
        <Section title="Repository (read-only)">
          <form
            className="space-y-3 p-4"
            onSubmit={(e) => {
              e.preventDefault();
              repo.mutate(repoPath);
            }}
          >
            <Field
              label="Local git repository"
              hint="Absolute path. Agents can list, read and search the files git shows (ignored files, .git and secrets stay hidden). Nothing is ever written to it."
            >
              <Input
                value={repoPath}
                onChange={(e) => setRepoPath(e.target.value)}
                placeholder="/Users/you/projects/thesis"
                aria-label="Repository path"
              />
            </Field>
            <ErrorNote error={repo.error} />
            <div className="flex gap-2">
              <Button type="submit" variant="primary" disabled={!repoPath.trim() || repo.isPending}>
                {project?.repo_path ? "Change repository" : "Attach repository"}
              </Button>
              {project?.repo_path && (
                <Button type="button" onClick={() => repo.mutate("")} disabled={repo.isPending}>
                  Detach
                </Button>
              )}
            </div>
          </form>
          {project?.repo_path && (
            <form
              className="space-y-3 border-t border-zinc-200 p-4 dark:border-zinc-800"
              onSubmit={(e) => {
                e.preventDefault();
                coding.mutate();
              }}
            >
              <p className="text-xs text-zinc-500">
                Coding tasks (Codex) work on their own branch in a git worktree. Commands they run can read
                only the worktree and this interpreter&apos;s environment, with no network.
              </p>
              <Field
                label="Python interpreter"
                hint={
                  project.repo_settings?.version
                    ? `Python ${project.repo_settings.version}; readable: ${(project.repo_settings.prefixes ?? []).join(", ")}`
                    : "Absolute path, e.g. /opt/miniconda3/envs/myenv/bin/python. Leave empty if code should not run."
                }
              >
                <Input
                  value={python}
                  onChange={(e) => setPython(e.target.value)}
                  aria-label="Python interpreter"
                />
              </Field>
              <Field label="PYTHONPATH (folders in the repository)" hint="Comma separated, e.g. src">
                <Input
                  value={pythonpath}
                  onChange={(e) => setPythonpath(e.target.value)}
                  aria-label="PYTHONPATH"
                />
              </Field>
              <Field
                label="Test commands"
                hint={
                  settings.jobs.available
                    ? "One per line, name: command. After a coding task with a tests.run grant, Coralfish runs them on its branch in a sandbox (no network, reads only the worktree, the interpreter and the data folders below). {python} is the interpreter above."
                    : `Saved, but not run on this system: ${settings.jobs.reason}`
                }
              >
                <Textarea
                  rows={3}
                  value={testCommands}
                  onChange={(e) => setTestCommands(e.target.value)}
                  placeholder="unit: {python} -m pytest -q -p no:cacheprovider tests"
                  aria-label="Test commands"
                />
              </Field>
              <Field
                label="Data folders tests may read"
                hint="Absolute paths outside the repository, one per line, read-only. Never your home folder or a hidden folder in it."
              >
                <Textarea
                  rows={2}
                  value={dataDirs}
                  onChange={(e) => setDataDirs(e.target.value)}
                  aria-label="Data folders"
                />
              </Field>
              <Field
                label="Experiment commands"
                hint="One per line, name: command. Agents give only the values of typed placeholders: {seed:int}, {lr:float}, {tag:word}, {algo:choice:ppo|sac}, {config:path:configs/}. {out} is the run's own output folder, the only place it can write. Runs need an experiment.run grant; at 'ask' you approve each run."
              >
                <Textarea
                  rows={3}
                  value={experiments}
                  onChange={(e) => setExperiments(e.target.value)}
                  placeholder="train: {python} -m mypkg.train --config {config:path:configs/} --seed {seed:int} --out {out}"
                  aria-label="Experiment commands"
                />
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Time limit per run (minutes)">
                  <Input
                    type="number"
                    min={1}
                    max={1440}
                    value={wallMin}
                    onChange={(e) => setWallMin(Number(e.target.value))}
                    aria-label="Run time limit"
                  />
                </Field>
                <Field label="Memory limit per run (GB)">
                  <Input
                    type="number"
                    min={1}
                    max={256}
                    value={memGb}
                    onChange={(e) => setMemGb(Number(e.target.value))}
                    aria-label="Run memory limit"
                  />
                </Field>
              </div>
              <ErrorNote error={coding.error} />
              <Button type="submit" disabled={coding.isPending}>
                Save coding settings
              </Button>
            </form>
          )}
        </Section>
      )}

      {show("permissions") && (
        <Section title="Permissions">
          <PermissionsPanel pid={pid} project={project} capabilities={settings.capabilities} />
        </Section>
      )}

      {show("limits") && (
        <Section title="Execution limits (new workflows)">
          <form
            className="grid gap-3 p-4 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              patch.mutate({ limits });
            }}
          >
            {(Object.keys(LIMIT_LABELS) as (keyof typeof LIMIT_LABELS)[]).map((k) => (
              <Field key={k} label={LIMIT_LABELS[k]}>
                <Input
                  type="number"
                  step="any"
                  min={0}
                  value={limits[k] ?? ""}
                  onChange={(e) => setLimits({ ...limits, [k]: Number(e.target.value) })}
                />
              </Field>
            ))}
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input
                type="checkbox"
                checked={limits.auto_staffing === true}
                onChange={(e) => setLimits({ ...limits, auto_staffing: e.target.checked })}
              />
              Add agents the Manager proposes without asking me (still within the checks and the team size
              limit)
            </label>
            <div className="sm:col-span-2">
              <Button type="submit" variant="primary">
                Save limits
              </Button>
            </div>
          </form>
        </Section>
      )}

      {show("security") && (
        <Section title="Security">
          <ul className="space-y-1 p-4 text-sm">
            <li>
              Shell execution: {settings.shell_enabled ? "enabled" : <Badge tone="emerald">disabled</Badge>}
            </li>
            <li>
              Writes to <code>documents/</code> and overwrites of existing files always need your approval.
            </li>
            <li>
              File access is confined to this project's workspace. Symbolic links and <code>..</code> paths
              are refused.
            </li>
          </ul>
        </Section>
      )}

      {show("project") && (
        <Section title="Project">
          <form
            className="flex gap-2 p-4"
            onSubmit={(e) => {
              e.preventDefault();
              patch.mutate({ name });
            }}
          >
            <Input value={name} onChange={(e) => setName(e.target.value)} aria-label="Project name" />
            <Button type="submit">Rename</Button>
          </form>
        </Section>
      )}

      {show("new") && (
        <Section title="New project">
          <form
            className="space-y-3 p-4"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <Field label="Name">
              <Input
                value={newProject.name}
                onChange={(e) => setNewProject({ ...newProject, name: e.target.value })}
                required
              />
            </Field>
            <Field label="Description">
              <Input
                value={newProject.description}
                onChange={(e) => setNewProject({ ...newProject, description: e.target.value })}
              />
            </Field>
            <Field label="Project context" hint="Saved as confirmed memory that every agent sees.">
              <Textarea
                rows={3}
                value={newProject.context}
                onChange={(e) => setNewProject({ ...newProject, context: e.target.value })}
              />
            </Field>
            <ErrorNote error={create.error} />
            <Button type="submit" variant="primary">
              Create project
            </Button>
          </form>
        </Section>
      )}
    </div>
  );
}
