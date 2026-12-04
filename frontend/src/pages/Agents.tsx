import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { AGENT_COLORS, AgentAvatar, CLI_LABEL, engineLabel } from "@/components/agent";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { ErrorNote, PageHeader } from "@/components/ui/page";
import { api, p } from "@/lib/api";
import { usePid, useProject } from "@/lib/project";
import { useAgents, useSettings } from "@/lib/queries";
import type { Agent } from "@/lib/types";
import { cn } from "@/lib/utils";

type Draft = Partial<Agent>;

const NEW_AGENT: Draft = {
  role: "custom",
  cli: "claude_code",
  cli_model: null,
  provider: "openai_compatible",
  tools: ["workspace.read_file", "workspace.write_note"],
  color: "sky",
  max_output_tokens: 4000,
  enabled: true,
};

function AgentForm({ pid, agent, onDone }: { pid: string; agent: Agent | null; onDone: (a: Agent) => void }) {
  const qc = useQueryClient();
  const { data: settings } = useSettings();
  const [d, setD] = useState<Draft>(agent ?? NEW_AGENT);
  const save = useMutation({
    mutationFn: () => {
      const body = {
        handle: d.handle,
        name: d.name,
        role: d.role,
        title: d.title,
        description: d.description,
        system_prompt: d.system_prompt,
        cli: d.cli,
        cli_model: d.cli_model || null,
        provider: d.provider,
        model: d.model,
        tools: d.tools,
        max_output_tokens: Number(d.max_output_tokens),
        reasoning_effort: d.reasoning_effort || null,
        color: d.color,
        enabled: d.enabled,
      };
      return agent
        ? api.patch<Agent>(p(pid, `/agents/${agent.id}`), body)
        : api.post<Agent>(p(pid, "/agents"), body);
    },
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ["agents", pid] });
      onDone(a);
    },
  });
  const set =
    (k: keyof Agent) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      setD({ ...d, [k]: e.target.value });
  const provider = settings?.providers.find((x) => x.id === d.provider);

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name">
          <Input value={d.name ?? ""} onChange={set("name")} required />
        </Field>
        <Field label="Handle" hint="Used for @mentions.">
          <Input
            value={d.handle ?? ""}
            onChange={set("handle")}
            required
            pattern="[a-z0-9][a-z0-9_-]{1,39}"
          />
        </Field>
        <Field label="Orchestration role" hint="Decides what the engine asks this agent to do.">
          <Select value={d.role} onChange={set("role")}>
            <option value="manager">Manager (plans, delegates, synthesises)</option>
            <option value="researcher">Researcher</option>
            <option value="reviewer">Reviewer (peer review)</option>
            <option value="custom">Custom specialist</option>
          </Select>
        </Field>
        <Field label="Display title">
          <Input value={d.title ?? ""} onChange={set("title")} />
        </Field>
        <Field
          label="Subscription CLI"
          hint="Subscription mode. A CLI that is not enabled in Settings falls back to a Manual Chat prompt."
        >
          <Select value={d.cli} onChange={set("cli")}>
            {(settings?.cli_choices ?? []).map((c) => (
              <option key={c} value={c}>
                {CLI_LABEL[c]}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="CLI model" hint="Optional alias such as sonnet or haiku. Empty = the CLI's default.">
          <Input value={d.cli_model ?? ""} onChange={set("cli_model")} placeholder="CLI default" />
        </Field>
        <Field
          label="API provider (optional Paid API mode)"
          hint={
            provider && !provider.configured
              ? "No API key configured: Paid API mode would fail for this agent."
              : "Only used in Paid API mode."
          }
        >
          <Select value={d.provider} onChange={set("provider")}>
            {settings?.providers.map((x) => (
              <option key={x.id} value={x.id}>
                {x.label} {x.configured ? "" : "(not configured)"}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="API model">
          <Input value={d.model ?? ""} onChange={set("model")} required placeholder="e.g. deepseek-v4-pro" />
        </Field>
        <Field label="Max output tokens per call">
          <Input
            type="number"
            min={256}
            max={128000}
            value={d.max_output_tokens ?? 4000}
            onChange={set("max_output_tokens")}
          />
        </Field>
        <Field
          label="Reasoning effort"
          hint="Sent to OpenAI-format providers (DeepSeek, OpenAI). Higher is slower and costs more."
        >
          <Select
            value={d.reasoning_effort ?? ""}
            onChange={(e) =>
              setD({ ...d, reasoning_effort: (e.target.value || null) as Agent["reasoning_effort"] })
            }
          >
            <option value="">Provider default</option>
            <option value="low">Low</option>
            <option value="high">High</option>
            <option value="max">Max</option>
          </Select>
        </Field>
        <Field label="Colour">
          <Select value={d.color} onChange={set("color")}>
            {AGENT_COLORS.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
        </Field>
      </div>
      <Field label="Description">
        <Input value={d.description ?? ""} onChange={set("description")} />
      </Field>
      <Field
        label="System prompt"
        hint="Platform safety rules and the JSON output contract are appended automatically."
      >
        <Textarea
          rows={6}
          value={d.system_prompt ?? ""}
          onChange={set("system_prompt")}
          className="font-mono text-xs"
        />
      </Field>
      <fieldset className="space-y-1.5">
        <legend className="text-xs font-medium text-zinc-600 dark:text-zinc-400">Tool permissions</legend>
        {settings?.tools.map((t) => (
          <label
            key={t.name}
            className={cn("flex items-start gap-2 text-sm", t.risk === "disabled" && "opacity-50")}
          >
            <input
              type="checkbox"
              className="mt-1"
              disabled={t.risk === "disabled"}
              checked={d.tools?.includes(t.name) ?? false}
              onChange={(e) =>
                setD({
                  ...d,
                  tools: e.target.checked
                    ? [...(d.tools ?? []), t.name]
                    : (d.tools ?? []).filter((x) => x !== t.name),
                })
              }
            />
            <span>
              <code className="text-xs">{t.name}</code>{" "}
              {t.risk === "gated" && <Badge tone="amber">always needs approval</Badge>}
              {t.risk === "disabled" && <Badge>disabled in v0.1</Badge>}
              <span className="block text-xs text-zinc-500">{t.description}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={d.enabled ?? true}
          onChange={(e) => setD({ ...d, enabled: e.target.checked })}
        />{" "}
        Enabled
      </label>
      <ErrorNote error={save.error} />
      <Button variant="primary" type="submit" disabled={save.isPending}>
        {agent ? "Save changes" : "Create agent"}
      </Button>
    </form>
  );
}

export function AgentsPage() {
  const pid = usePid();
  const project = useProject();
  const { data: agents } = useAgents(pid);
  const [sel, setSel] = useState<string | "new" | null>(null);
  const current = sel === "new" ? null : (agents?.find((a) => a.id === (sel ?? agents?.[0]?.id)) ?? null);
  const showForm = sel === "new" || current;

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Agents"
        description="Roles are independent of vendors: put agents on different subscription CLIs so they really hand work to each other."
        actions={
          <Button size="sm" onClick={() => setSel("new")}>
            <Plus className="h-3.5 w-3.5" /> New agent
          </Button>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <ul className="shrink-0 overflow-y-auto border-b border-zinc-200 md:w-72 md:border-r md:border-b-0 dark:border-zinc-800">
          {agents?.map((a) => (
            <li key={a.id}>
              <button
                type="button"
                onClick={() => setSel(a.id)}
                className={cn(
                  "flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-zinc-50 dark:hover:bg-zinc-900",
                  current?.id === a.id && "bg-zinc-100 dark:bg-zinc-900",
                )}
              >
                <AgentAvatar agent={a} />
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium">{a.name}</span>
                  <span className="block truncate text-xs text-zinc-500">
                    @{a.handle} · {engineLabel(a, project?.mode)}
                  </span>
                </span>
                {!a.enabled && <Badge className="ml-auto">off</Badge>}
              </button>
            </li>
          ))}
        </ul>
        <div className="flex-1 overflow-y-auto p-4 sm:p-6">
          {project?.mode === "mock" && (
            <p className="mb-4 rounded-md bg-violet-50 px-3 py-2 text-xs text-violet-800 dark:bg-violet-500/10 dark:text-violet-300">
              This project is in Mock mode, so every reply is simulated. Switch to Subscription or Manual Chat
              in Settings.
            </p>
          )}
          {showForm && (
            <AgentForm key={current?.id ?? "new"} pid={pid} agent={current} onDone={(a) => setSel(a.id)} />
          )}
        </div>
      </div>
    </div>
  );
}
