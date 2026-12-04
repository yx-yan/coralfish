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
import type { Limits, Project } from "@/lib/types";
import { cn } from "@/lib/utils";

const LIMIT_LABELS: Record<keyof Limits, string> = {
  max_iterations: "Max model calls per workflow",
  max_tokens: "Max tokens per workflow",
  max_cost_usd: "Max estimated cost (USD)",
  timeout_s: "Execution timeout (seconds)",
  retry_limit: "Retries per failed call",
  max_revisions: "Max re-plans",
};

export function SettingsPage() {
  const project = useProject();
  const { data: settings } = useSettings();
  if (!project || !settings) return null;
  // Remount when the project changes so the form state starts from the saved values.
  return <SettingsForm key={project.id} />;
}

function SettingsForm() {
  const pid = usePid();
  const project = useProject();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { data: settings } = useSettings();
  const [name, setName] = useState(project?.name ?? "");
  const [limits, setLimits] = useState<Partial<Limits>>(project?.limits ?? {});
  const [ack, setAck] = useState(false);
  const [newProject, setNewProject] = useState({ name: "", description: "", context: "" });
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
    <div className="h-full overflow-y-auto">
      <PageHeader title="Settings" />
      <div className="mx-auto max-w-3xl space-y-5 p-4 sm:p-6">
        <Section title="Model mode">
          <div className="space-y-3 p-4 text-sm">
            <div className="grid gap-2 sm:grid-cols-2">
              {(["mock", "live"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => m === "mock" && patch.mutate({ mode: "mock" })}
                  className={cn(
                    "rounded-lg border p-3 text-left",
                    project.mode === m
                      ? "border-indigo-500 ring-2 ring-indigo-500/20"
                      : "border-zinc-200 dark:border-zinc-800",
                  )}
                  aria-pressed={project.mode === m}
                >
                  <div className="font-medium">{m === "mock" ? "Mock (simulated)" : "Live (API)"}</div>
                  <div className="mt-0.5 text-xs text-zinc-500">
                    {m === "mock"
                      ? "Free and offline. Replies are labelled as simulated."
                      : "Each agent calls its configured provider with your API key."}
                  </div>
                </button>
              ))}
            </div>
            {!live && (
              <div className="rounded-md border border-sky-200 bg-sky-50 p-3 text-xs text-sky-900 dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-200">
                <p className="font-medium">Before switching to Live mode</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  <li>
                    Prompts, agent context, project memory and referenced files are sent to third-party cloud
                    model providers and leave this machine.
                  </li>
                  <li>
                    API usage is billed per token by each provider. Chat subscriptions do not include API
                    credit.
                  </li>
                  <li>Execution limits below stop a workflow safely when reached.</li>
                </ul>
                <label className="mt-2 flex items-center gap-2">
                  <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> I
                  understand that content will be sent to cloud providers.
                </label>
                <Button
                  className="mt-2"
                  size="sm"
                  variant="primary"
                  disabled={!ack}
                  onClick={() => patch.mutate({ mode: "live", acknowledge_cloud: true })}
                >
                  Switch to Live mode
                </Button>
              </div>
            )}
            <ErrorNote error={patch.error} />
          </div>
        </Section>

        <Section title="Providers">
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

        <Section title="Execution limits (new workflows)">
          <form
            className="grid gap-3 p-4 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              patch.mutate({ limits });
            }}
          >
            {(Object.keys(LIMIT_LABELS) as (keyof Limits)[]).map((k) => (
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
            <div className="sm:col-span-2">
              <Button type="submit" variant="primary">
                Save limits
              </Button>
            </div>
          </form>
        </Section>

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
      </div>
    </div>
  );
}
