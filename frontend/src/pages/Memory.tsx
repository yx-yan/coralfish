import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { MemoryStatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { Empty, ErrorNote, PageHeader } from "@/components/ui/page";
import { api, p } from "@/lib/api";
import { usePid } from "@/lib/project";
import { useMemory, useSettings } from "@/lib/queries";
import { humanize, timeAgo } from "@/lib/utils";

/** `embedded`: inside the Project settings sheet, without the page header. */
export function MemoryPage({ embedded = false }: { embedded?: boolean }) {
  const pid = usePid();
  const qc = useQueryClient();
  const { data: settings } = useSettings();
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState({ kind: "project_context", title: "", content: "" });
  const { data: items } = useMemory(pid, q, kind);
  const refresh = () => qc.invalidateQueries({ queryKey: ["memory", pid] });
  const add = useMutation({
    mutationFn: () => api.post(p(pid, "/memory"), { ...draft, status: "confirmed" }),
    onSuccess: () => {
      setAdding(false);
      setDraft({ kind: "project_context", title: "", content: "" });
      refresh();
    },
  });
  const confirmItem = useMutation({
    mutationFn: (id: string) => api.patch(p(pid, `/memory/${id}`), { status: "confirmed" }),
    onSuccess: refresh,
  });
  const del = useMutation({
    mutationFn: (id: string) => api.del(p(pid, `/memory/${id}`)),
    onSuccess: refresh,
  });

  const addButton = (
    <Button size="sm" onClick={() => setAdding((v) => !v)}>
      <Plus className="h-3.5 w-3.5" /> Add memory
    </Button>
  );
  return (
    <div className={embedded ? "" : "h-full overflow-y-auto"}>
      {embedded ? (
        <div className="mb-4 flex justify-end">{addButton}</div>
      ) : (
        <PageHeader
          title="Project Memory"
          description="Shared, persistent memory that every agent can retrieve. Only you can mark an item as confirmed."
          actions={addButton}
        />
      )}
      <div className={embedded ? "space-y-4" : "mx-auto max-w-4xl space-y-4 p-4 sm:p-6"}>
        {adding && (
          <form
            className="space-y-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800"
            onSubmit={(e) => {
              e.preventDefault();
              add.mutate();
            }}
          >
            <div className="grid gap-3 sm:grid-cols-[180px_1fr]">
              <Field label="Kind">
                <Select value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })}>
                  {settings?.memory_kinds.map((k) => (
                    <option key={k} value={k}>
                      {humanize(k)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Title">
                <Input
                  value={draft.title}
                  onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                  required
                />
              </Field>
            </div>
            <Field label="Content" hint="Saved as confirmed by you.">
              <Textarea
                rows={4}
                value={draft.content}
                onChange={(e) => setDraft({ ...draft, content: e.target.value })}
                required
              />
            </Field>
            <ErrorNote error={add.error} />
            <Button variant="primary" type="submit">
              Save
            </Button>
          </form>
        )}
        <div className="flex flex-wrap gap-2">
          <Input
            className="max-w-xs"
            placeholder="Search memory…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            aria-label="Search memory"
          />
          <Select
            className="w-48"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            aria-label="Kind filter"
          >
            <option value="">All kinds</option>
            {settings?.memory_kinds.map((k) => (
              <option key={k} value={k}>
                {humanize(k)}
              </option>
            ))}
          </Select>
        </div>
        {items?.length === 0 && <Empty>No memory items match.</Empty>}
        <ul className="divide-y divide-zinc-200 rounded-lg border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
          {items?.map((m) => (
            <li key={m.id} className="group px-4 py-3" data-testid="memory-item">
              <div className="flex flex-wrap items-center gap-2">
                <Badge>{humanize(m.kind)}</Badge>
                <MemoryStatusBadge status={m.status} />
                <span className="text-sm font-medium">{m.title}</span>
                <span className="ml-auto text-[11px] text-zinc-400">
                  {m.source === "human" ? "You" : "@" + m.source} · {timeAgo(m.created_at)}
                </span>
              </div>
              <p className="mt-1 text-sm whitespace-pre-wrap text-zinc-600 dark:text-zinc-400">{m.content}</p>
              <div className="mt-1.5 flex gap-1 opacity-70 group-hover:opacity-100">
                {m.status !== "confirmed" && (
                  <Button size="sm" variant="ghost" onClick={() => confirmItem.mutate(m.id)}>
                    <Check className="h-3 w-3" /> Confirm
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => confirm("Delete this memory item?") && del.mutate(m.id)}
                >
                  <Trash2 className="h-3 w-3" /> Delete
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
