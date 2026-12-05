import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, p } from "@/lib/api";
import type { Capability, CeilingEntry, PermissionLevel, Project } from "@/lib/types";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Select, Textarea } from "./ui/field";
import { ErrorNote } from "./ui/page";

const LEVEL_HELP: Record<PermissionLevel, string> = {
  off: "never available",
  ask: "you approve each task's request",
  delegate: "the manager may grant it within this scope",
};

/** The permission ceiling (ADR 0008): only the human edits it; the backend checks every grant. */
export function PermissionsPanel({
  pid,
  project,
  capabilities,
}: {
  pid: string;
  project: Project;
  capabilities: Capability[];
}) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Record<string, CeilingEntry>>(project.permissions);
  const [scopeText, setScopeText] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(project.permissions).map(([k, v]) => [k, v.scope.join("\n")])),
  );
  const save = useMutation({
    mutationFn: () => {
      const body = Object.fromEntries(
        capabilities
          .filter((c) => c.available)
          .map((c) => [
            c.name,
            {
              level: draft[c.name]?.level ?? c.default.level,
              scope: (scopeText[c.name] ?? "")
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean),
            },
          ]),
      );
      return api.patch<Project>(p(pid), { permissions: body });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });

  return (
    <form
      className="divide-y divide-zinc-200 dark:divide-zinc-800"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      {capabilities.map((c) => {
        const entry = draft[c.name] ?? c.default;
        const locked = !c.available || c.levels.length === 1;
        return (
          <div key={c.name} className="grid gap-2 px-4 py-3 text-sm sm:grid-cols-[1fr_10rem]">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{c.label}</span>
                <code className="text-xs text-zinc-500">{c.name}</code>
                {!c.available && <Badge>Available in a later step</Badge>}
              </div>
              <p className="text-xs text-zinc-500">{LEVEL_HELP[entry.level]}</p>
              {c.available && c.name !== "network" && (
                <Textarea
                  rows={2}
                  className="mt-2 font-mono text-xs"
                  value={scopeText[c.name] ?? ""}
                  onChange={(e) => setScopeText({ ...scopeText, [c.name]: e.target.value })}
                  aria-label={`${c.name} scope`}
                  placeholder={
                    c.name === "tests.run" || c.name === "experiment.run"
                      ? "One command name per line (from Coding settings), or * for all"
                      : "One path pattern per line, e.g.\nsrc/**\nreports/**"
                  }
                />
              )}
            </div>
            <Select
              value={entry.level}
              disabled={locked}
              aria-label={`${c.name} level`}
              onChange={(e) =>
                setDraft({ ...draft, [c.name]: { ...entry, level: e.target.value as PermissionLevel } })
              }
            >
              {(locked ? [entry.level] : c.levels).map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </Select>
          </div>
        );
      })}
      <div className="space-y-2 px-4 py-3">
        <ErrorNote error={save.error} />
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Save permissions
        </Button>
        <p className="text-xs text-zinc-500">
          Applies at once, also to tasks already planned. A permission you approved for a task may go beyond
          this scope, but never past <code>off</code>.
        </p>
      </div>
    </form>
  );
}
