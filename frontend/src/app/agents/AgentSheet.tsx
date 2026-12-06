import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { type AgentTone, TONES, agentLook, pickedTone, toneColor, toneValue } from "@/lib/agentLook";
import { api, p } from "@/lib/api";
import { useSettings } from "@/lib/queries";
import type { Agent, CliId } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AgentMark } from "@/ui/AgentMark";
import { Button } from "@/ui/Button";
import { Chip } from "@/ui/Chip";
import { CloseIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";
import { CliChoice, ModelChoice } from "./engine";

const ROLES: { id: Agent["role"]; label: string }[] = [
  { id: "custom", label: "Agent" },
  { id: "researcher", label: "Researcher" },
  { id: "reviewer", label: "Reviewer" },
  { id: "manager", label: "Manager" },
];
const EFFORTS: { id: Agent["reasoning_effort"]; label: string }[] = [
  { id: null, label: "Default" },
  { id: "low", label: "Low" },
  { id: "high", label: "High" },
  { id: "max", label: "Max" },
];
const NEW_TOOLS = ["workspace.read_file", "workspace.write_note"];
const field =
  "rounded-xl border border-ros-line bg-ros-bg px-3.5 outline-none focus:border-ros-line2 leading-relaxed";

function Row({ label, htmlFor, children }: { label: string; htmlFor?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      {htmlFor ? (
        <label htmlFor={htmlFor} className="text-[12.5px] text-ros-muted">
          {label}
        </label>
      ) : (
        <span className="text-[12.5px] text-ros-muted">{label}</span>
      )}
      {children}
    </div>
  );
}

function RadioChips<T extends string | null>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { id: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <Row label={label}>
      <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1.5">
        {options.map((o) => (
          <Chip
            key={o.label}
            role="radio"
            aria-checked={value === o.id}
            selected={value === o.id}
            onClick={() => onChange(o.id)}
          >
            {o.label}
          </Chip>
        ))}
      </div>
    </Row>
  );
}

function Fold({ label, children }: { label: string; children: ReactNode }) {
  return (
    <details className="group rounded-xl border border-ros-line px-3.5 py-1">
      <summary className="flex min-h-10 cursor-pointer items-center text-[13px] text-ros-muted select-none hover:text-ros-ink">
        {label}
      </summary>
      <div className="flex flex-col gap-4 pt-2 pb-3">{children}</div>
    </details>
  );
}

type Draft = Pick<
  Agent,
  | "name"
  | "role"
  | "cli"
  | "cli_model"
  | "color"
  | "description"
  | "system_prompt"
  | "handle"
  | "tools"
  | "reasoning_effort"
  | "provider"
  | "model"
  | "max_output_tokens"
>;

const draftOf = (a: Agent | null): Draft => ({
  name: a?.name ?? "",
  role: a?.role ?? "custom",
  cli: (a?.cli ?? "claude_code") as CliId,
  cli_model: a?.cli_model ?? null,
  color: a?.color ?? "",
  description: a?.description ?? "",
  system_prompt: a?.system_prompt ?? "",
  handle: a?.handle ?? "",
  tools: a?.tools ?? NEW_TOOLS,
  reasoning_effort: a?.reasoning_effort ?? null,
  provider: a?.provider ?? "",
  model: a?.model ?? "",
  max_output_tokens: a?.max_output_tokens ?? 4000,
});

function AgentForm({
  pid,
  agent,
  nextPosition,
  onClose,
}: {
  pid: string;
  agent: Agent | null;
  nextPosition: number;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { data: settings } = useSettings();
  const [d, setD] = useState<Draft>(() => draftOf(agent));
  const [confirm, setConfirm] = useState(false);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  const position = agent?.position ?? nextPosition;
  const look = agentLook(position, d.color);
  const byPosition = agentLook(position).tone;
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["agents", pid] });
    qc.invalidateQueries({ queryKey: ["agent-status", pid] });
  };

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name: d.name.trim(),
        role: d.role,
        cli: d.cli,
        cli_model: d.cli_model,
        description: d.description.trim(),
        system_prompt: d.system_prompt,
        tools: d.tools,
        reasoning_effort: d.reasoning_effort,
        max_output_tokens: Number(d.max_output_tokens),
        ...(d.provider &&
        d.model.trim() &&
        (d.provider !== agent?.provider || d.model.trim() !== agent?.model)
          ? { provider: d.provider, model: d.model.trim() }
          : {}),
        ...(pickedTone(d.color) ? { color: d.color } : {}),
        ...(d.handle.trim() && d.handle.trim() !== agent?.handle ? { handle: d.handle.trim() } : {}),
      };
      return agent
        ? api.patch<Agent>(p(pid, `/agents/${agent.id}`), body)
        : api.post<Agent>(p(pid, "/agents"), body);
    },
    onSuccess: () => {
      refresh();
      onClose();
    },
  });
  const archive = useMutation({
    mutationFn: () => api.del<{ result: "archived" | "deleted" }>(p(pid, `/agents/${agent?.id}`)),
    onSuccess: () => {
      refresh();
      onClose();
    },
  });
  const keep = useMutation({
    mutationFn: () => api.post<Agent>(p(pid, `/agents/${agent?.id}/keep`)),
    onSuccess: refresh,
  });
  const error = (save.error ?? archive.error ?? keep.error) as Error | null;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (d.name.trim() && !save.isPending) save.mutate();
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-5 p-8">
      <div className="flex items-center gap-3">
        <AgentMark {...look} size={34} />
        <h2 className="min-w-0 flex-1 truncate font-display text-[28px] font-normal tracking-tight">
          {agent ? agent.name : "New agent"}
        </h2>
        {agent?.temporary && (
          <Button
            size="sm"
            title="Added by the Manager for one workflow; archived when it ends unless kept"
            disabled={keep.isPending}
            onClick={() => keep.mutate()}
          >
            Keep
          </Button>
        )}
        <Button variant="ghost" size="icon" className="-mr-2" aria-label="Close" onClick={onClose}>
          <CloseIcon />
        </Button>
      </div>

      <Row label="Name" htmlFor="ag-name">
        <input
          id="ag-name"
          value={d.name}
          onChange={(e) => set("name", e.target.value)}
          maxLength={80}
          required
          className={cn(field, "h-11 text-[16px]")}
        />
      </Row>

      <RadioChips label="Role" options={ROLES} value={d.role} onChange={(v) => set("role", v)} />

      <Row label="Runs on">
        <CliChoice
          value={d.cli}
          onChange={(cli) => setD((x) => ({ ...x, cli, cli_model: cli === x.cli ? x.cli_model : null }))}
        />
      </Row>

      <Row label="Model">
        <ModelChoice key={d.cli} cli={d.cli} value={d.cli_model} onChange={(m) => set("cli_model", m)} />
      </Row>

      <RadioChips
        label="Effort"
        options={EFFORTS}
        value={d.reasoning_effort}
        onChange={(v) => set("reasoning_effort", v)}
      />

      <Row label="Colour">
        <div role="radiogroup" aria-label="Colour" className="flex gap-1">
          {Array.from({ length: TONES }, (_, i) => (i + 1) as AgentTone).map((t) => (
            <button
              key={t}
              type="button"
              role="radio"
              aria-checked={look.tone === t}
              aria-label={`Colour ${t}${t === byPosition ? " (default)" : ""}`}
              onClick={() => set("color", toneValue(t))}
              className="flex h-11 w-11 items-center justify-center rounded-xl hover:bg-ros-hover"
            >
              <span
                className={cn(
                  "h-6 w-6 rounded-full",
                  look.tone === t && "ring-2 ring-ros-ink ring-offset-2 ring-offset-ros-card",
                )}
                style={{ background: toneColor(t) }}
              />
            </button>
          ))}
        </div>
      </Row>

      <Row label="What it does" htmlFor="ag-what">
        <textarea
          id="ag-what"
          value={d.description}
          onChange={(e) => set("description", e.target.value)}
          rows={2}
          maxLength={2000}
          className={cn(field, "resize-y py-2.5")}
        />
      </Row>

      <Fold label="Instructions">
        <Row label="Handle" htmlFor="ag-handle">
          <input
            id="ag-handle"
            value={d.handle}
            onChange={(e) => set("handle", e.target.value.toLowerCase())}
            placeholder="From the name"
            maxLength={40}
            className={cn(field, "h-10 font-code text-[12.5px]")}
          />
        </Row>
        <Row label="System prompt" htmlFor="ag-prompt">
          <textarea
            id="ag-prompt"
            value={d.system_prompt}
            onChange={(e) => set("system_prompt", e.target.value)}
            rows={7}
            maxLength={20000}
            className={cn(field, "resize-y py-2.5 font-code text-[12.5px]")}
          />
        </Row>
      </Fold>

      <Fold label="Tools">
        <fieldset className="flex flex-col gap-1">
          <legend className="sr-only">Tools</legend>
          {(settings?.tools ?? []).map((t) => {
            const off = t.risk === "disabled";
            return (
              <label
                key={t.name}
                className={cn("flex min-h-10 items-start gap-2.5 py-1", off && "opacity-50")}
              >
                <input
                  type="checkbox"
                  className="mt-1 accent-ros-ink"
                  disabled={off}
                  checked={d.tools.includes(t.name)}
                  onChange={(e) =>
                    set(
                      "tools",
                      e.target.checked ? [...d.tools, t.name] : d.tools.filter((x) => x !== t.name),
                    )
                  }
                />
                <span className="min-w-0">
                  <span className="font-code text-[12.5px]">{t.name}</span>
                  {t.risk === "gated" && <span className="ml-2 text-xs text-ros-muted">asks you first</span>}
                  {off && <span className="ml-2 text-xs text-ros-muted">not available</span>}
                  <span className="block text-xs text-ros-muted">{t.description}</span>
                </span>
              </label>
            );
          })}
        </fieldset>
      </Fold>

      <Fold label="Paid API">
        <p className="text-[12.5px] text-ros-muted">
          {settings?.allow_paid_api
            ? "Used only when the project runs in Paid API mode."
            : "Paid API mode is off on this install; these fields are kept for when it is turned on."}
        </p>
        <Row label="API provider" htmlFor="ag-provider">
          <select
            id="ag-provider"
            value={d.provider}
            onChange={(e) => set("provider", e.target.value)}
            className={cn(field, "h-10 text-[14px]")}
          >
            {!agent && <option value="">Default</option>}
            {agent && !settings?.providers.some((x) => x.id === agent.provider) && (
              <option value={agent.provider}>{agent.provider}</option>
            )}
            {(settings?.providers ?? []).map((x) => (
              <option key={x.id} value={x.id}>
                {x.label}
                {x.configured ? "" : " (no key)"}
              </option>
            ))}
          </select>
        </Row>
        <Row label="API model" htmlFor="ag-model">
          <input
            id="ag-model"
            value={d.model}
            onChange={(e) => set("model", e.target.value)}
            placeholder="e.g. deepseek-v4-pro"
            maxLength={80}
            className={cn(field, "h-10 font-code text-[12.5px]")}
          />
        </Row>
        <Row label="Max output tokens per call" htmlFor="ag-max">
          <input
            id="ag-max"
            type="number"
            min={256}
            max={128000}
            value={d.max_output_tokens}
            onChange={(e) => set("max_output_tokens", Number(e.target.value))}
            className={cn(field, "h-10 w-40 font-code text-[12.5px]")}
          />
        </Row>
      </Fold>

      {error && (
        <p role="alert" className="text-[13px] text-[var(--ros-agent-4)]">
          {error.message}
        </p>
      )}
      <div className="mt-1 flex items-center gap-2">
        {agent &&
          (confirm ? (
            <>
              <Button variant="quiet" onClick={() => archive.mutate()} disabled={archive.isPending}>
                Archive {agent.name}
              </Button>
              <Button variant="ghost" onClick={() => setConfirm(false)}>
                Keep
              </Button>
            </>
          ) : (
            <Button variant="ghost" onClick={() => setConfirm(true)}>
              Archive
            </Button>
          ))}
        <Button variant="ghost" className="ml-auto" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={!d.name.trim() || save.isPending}>
          {agent ? "Save" : "Add"}
        </Button>
      </div>
    </form>
  );
}

function InactiveAgents({ pid, all }: { pid: string; all: Agent[] }) {
  const qc = useQueryClient();
  const revive = useMutation({
    mutationFn: ({ id, restore }: { id: string; restore: boolean }) =>
      restore
        ? api.post<Agent>(p(pid, `/agents/${id}/restore`))
        : api.patch<Agent>(p(pid, `/agents/${id}`), { enabled: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["agents", pid] });
      qc.invalidateQueries({ queryKey: ["agent-status", pid] });
    },
  });
  const groups = [
    {
      title: "Turned off",
      action: "Turn on",
      restore: false,
      items: all.filter((a) => !a.archived_at && !a.enabled),
    },
    { title: "Archived", action: "Restore", restore: true, items: all.filter((a) => a.archived_at) },
  ].filter((g) => g.items.length > 0);
  if (!groups.length) return null;
  return (
    <div className="border-t border-ros-line px-8 py-5">
      {groups.map((g, gi) => (
        <div key={g.title} className={gi > 0 ? "mt-3" : undefined}>
          <div className="text-[12.5px] text-ros-muted">{g.title}</div>
          <ul className="mt-2 flex flex-col">
            {g.items.map((a) => (
              <li key={a.id} className="flex items-center gap-3 py-1">
                <AgentMark {...agentLook(a.position, a.color)} size={22} />
                <span className="min-w-0 flex-1 truncate">{a.name}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => revive.mutate({ id: a.id, restore: g.restore })}
                  disabled={revive.isPending}
                >
                  {g.action}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

export function AgentSheet({
  pid,
  agent,
  open,
  onClose,
}: {
  pid: string;
  agent: Agent | null;
  open: boolean;
  onClose: () => void;
}) {
  const { data: all } = useQuery({
    queryKey: ["agents", pid, "archived"],
    queryFn: () => api.get<Agent[]>(p(pid, "/agents?archived=true")),
    enabled: open,
  });
  const nextPosition = Math.max(-1, ...(all ?? []).map((a) => a.position)) + 1;
  return (
    <Sheet
      open={open}
      onClose={onClose}
      label={agent ? `Edit ${agent.name}` : "New agent"}
      className="max-w-[600px]"
    >
      <AgentForm
        key={agent?.id ?? "new"}
        pid={pid}
        agent={agent}
        nextPosition={nextPosition}
        onClose={onClose}
      />
      {!agent && <InactiveAgents pid={pid} all={all ?? []} />}
    </Sheet>
  );
}
