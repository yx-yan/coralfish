import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api, p } from "@/lib/api";
import { type AgentTone, TONES, agentLook, pickedTone, toneColor, toneValue } from "@/lib/agentLook";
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

const field =
  "rounded-xl border border-ros-line bg-ros-bg px-3.5 outline-none focus:border-ros-line2 leading-relaxed";

function Label({ htmlFor, children }: { htmlFor?: string; children: string }) {
  return (
    <label htmlFor={htmlFor} className="text-[12.5px] text-ros-muted">
      {children}
    </label>
  );
}

type Draft = {
  name: string;
  role: Agent["role"];
  cli: CliId;
  cli_model: string | null;
  color: string;
  description: string;
  system_prompt: string;
  handle: string;
};

const draftOf = (a: Agent | null): Draft => ({
  name: a?.name ?? "",
  role: a?.role ?? "custom",
  cli: a?.cli ?? "claude_code",
  cli_model: a?.cli_model ?? null,
  color: a?.color ?? "",
  description: a?.description ?? "",
  system_prompt: a?.system_prompt ?? "",
  handle: a?.handle ?? "",
});

/** New / edit agent (docs/redesign-v2.md 4): name, role, CLI, model, colour, what it does, and the
 * instructions folded away. Editing adds Archive: an agent with history is kept for the record, one
 * without is deleted. */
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
        ...(pickedTone(d.color) ? { color: d.color } : {}),
        ...(agent && d.handle.trim() !== agent.handle ? { handle: d.handle.trim() } : {}),
        ...(!agent && d.handle.trim() ? { handle: d.handle.trim() } : {}),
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

      <div className="flex flex-col gap-2">
        <Label htmlFor="ag-name">Name</Label>
        <input
          id="ag-name"
          value={d.name}
          onChange={(e) => set("name", e.target.value)}
          maxLength={80}
          required
          className={cn(field, "h-11 text-[16px]")}
        />
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-[12.5px] text-ros-muted">Role</span>
        <div role="radiogroup" aria-label="Role" className="flex flex-wrap gap-1.5">
          {ROLES.map((r) => (
            <Chip
              key={r.id}
              role="radio"
              aria-checked={d.role === r.id}
              selected={d.role === r.id}
              onClick={() => set("role", r.id)}
            >
              {r.label}
            </Chip>
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-[12.5px] text-ros-muted">Runs on</span>
        <CliChoice
          value={d.cli}
          onChange={(cli) => setD((x) => ({ ...x, cli, cli_model: cli === x.cli ? x.cli_model : null }))}
        />
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-[12.5px] text-ros-muted">Model</span>
        <ModelChoice key={d.cli} cli={d.cli} value={d.cli_model} onChange={(m) => set("cli_model", m)} />
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-[12.5px] text-ros-muted">Colour</span>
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
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="ag-what">What it does</Label>
        <textarea
          id="ag-what"
          value={d.description}
          onChange={(e) => set("description", e.target.value)}
          rows={2}
          maxLength={2000}
          className={cn(field, "resize-y py-2.5")}
        />
      </div>

      <details className="group rounded-xl border border-ros-line px-3.5 py-1">
        <summary className="flex min-h-10 cursor-pointer items-center text-[13px] text-ros-muted select-none hover:text-ros-ink">
          Instructions
        </summary>
        <div className="flex flex-col gap-4 pt-2 pb-3">
          <div className="flex flex-col gap-2">
            <Label htmlFor="ag-handle">Handle</Label>
            <input
              id="ag-handle"
              value={d.handle}
              onChange={(e) => set("handle", e.target.value.toLowerCase())}
              placeholder="From the name"
              maxLength={40}
              className={cn(field, "h-10 font-code text-[12.5px]")}
            />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="ag-prompt">System prompt</Label>
            <textarea
              id="ag-prompt"
              value={d.system_prompt}
              onChange={(e) => set("system_prompt", e.target.value)}
              rows={7}
              maxLength={20000}
              className={cn(field, "resize-y py-2.5 font-code text-[12.5px]")}
            />
          </div>
        </div>
      </details>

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

/** Archived agents of the project, each with Restore. Shown under the New agent form. */
function Archived({ pid, all }: { pid: string; all: Agent[] }) {
  const qc = useQueryClient();
  const restore = useMutation({
    mutationFn: (id: string) => api.post<Agent>(p(pid, `/agents/${id}/restore`)),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["agents", pid] });
      qc.invalidateQueries({ queryKey: ["agent-status", pid] });
    },
  });
  const archived = all.filter((a) => a.archived_at);
  if (!archived.length) return null;
  return (
    <div className="border-t border-ros-line px-8 py-5">
      <div className="text-[12.5px] text-ros-muted">Archived</div>
      <ul className="mt-2 flex flex-col">
        {archived.map((a) => (
          <li key={a.id} className="flex items-center gap-3 py-1">
            <AgentMark {...agentLook(a.position, a.color)} size={22} />
            <span className="min-w-0 flex-1 truncate">{a.name}</span>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => restore.mutate(a.id)}
              disabled={restore.isPending}
            >
              Restore
            </Button>
          </li>
        ))}
      </ul>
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
  /** null = a new agent. */
  agent: Agent | null;
  open: boolean;
  onClose: () => void;
}) {
  // Every agent, archived ones too: positions are never reused (the backend takes max + 1).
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
      {!agent && <Archived pid={pid} all={all ?? []} />}
    </Sheet>
  );
}
