import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "@/lib/api";
import { agentLook } from "@/lib/agentLook";
import { useGateway, useProjects, useSettings } from "@/lib/queries";
import type { FolderPreview, Project } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AgentMark } from "@/ui/AgentMark";
import { Button } from "@/ui/Button";
import { BranchIcon, CloseIcon, FolderIcon, FolderOpenIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";

const LAYOUT = [
  "README.md",
  "canvas.json",
  "notes/",
  "literature/",
  "data/",
  "experiments/",
  "reports/",
  "documents/",
];

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function Place({
  on,
  onClick,
  icon,
  title,
  hint,
  disabled,
}: {
  on: boolean;
  onClick: () => void;
  disabled?: boolean;
  icon: React.ReactNode;
  title: string;
  hint: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "flex flex-col items-start gap-1.5 rounded-2xl border-[1.5px] p-4 text-left transition-colors disabled:opacity-50",
        on ? "border-ros-ink bg-ros-bg" : "border-ros-line hover:bg-ros-hover",
      )}
    >
      {icon}
      <span className="font-medium">{title}</span>
      <span className="w-full truncate text-[12.5px] text-ros-muted" title={hint}>
        {hint}
      </span>
    </button>
  );
}

type Placement = "own" | "repo" | "folder";

const baseName = (path: string) => path.trim().replace(/\/+$/, "").split("/").pop() ?? "";

/** Tree lines for the "On your Mac" preview. */
function tree(preview: FolderPreview & { ok: true }, placement: Placement): string[] {
  if (placement === "folder")
    return [`${preview.display}/`, "  your files, as they are", "  .coralfish/   (added)"];
  const inRepo = placement === "repo";
  const parts = preview.display.split("/");
  const slug = parts.pop() ?? "";
  if (!inRepo) return [`${parts.join("/")}/`, `  ${slug}/`, ...LAYOUT.map((n) => `    ${n}`)];
  parts.pop(); // research
  return [`${parts.join("/")}/`, "  research/", `    ${slug}/`, ...LAYOUT.map((n) => `      ${n}`)];
}

export function NewProjectSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [context, setContext] = useState("");
  const [placement, setPlacement] = useState<Placement>("own");
  const inRepo = placement === "repo";
  const inPlace = placement === "folder";
  const [repo, setRepo] = useState("");
  const [folder, setFolder] = useState("");
  const [slug, setSlug] = useState("");
  const { data: settings } = useSettings(open);
  const { data: gateway } = useGateway(open);
  const readyClis = (gateway?.adapters ?? [])
    .filter((a) => a.enabled)
    .map((a) => a.label.replace(/ CLI$/, ""));
  // Your subscriptions when a CLI is ready here, else Mock; the human can switch either way.
  const [runsOn, setRunsOn] = useState<"subscription" | "mock" | null>(null);
  const mode = runsOn ?? (readyClis.length ? "subscription" : "mock");
  const { data: projects } = useProjects(open);
  const knownRepos = useMemo(
    () => [...new Set((projects ?? []).map((p) => p.repo_path).filter((r): r is string => !!r))],
    [projects],
  );

  const q = useDebounced({ name, placement, repo, slug, folder });
  const params = new URLSearchParams({
    name: q.name,
    placement: q.placement,
    repo_path: q.repo,
    slug: q.slug,
    folder_path: q.folder,
  });
  const { data: preview } = useQuery({
    queryKey: ["folder-preview", params.toString()],
    queryFn: () => api.get<FolderPreview>(`/api/projects/folder-preview?${params}`),
    enabled: open && (q.placement === "folder" ? !!q.folder.trim() : !!(q.name.trim() || q.slug)),
  });
  const projectName = name.trim() || (inPlace ? baseName(folder) : "");

  const qc = useQueryClient();
  const navigate = useNavigate();
  const create = useMutation({
    mutationFn: () =>
      api.post<Project>("/api/projects", {
        name: projectName,
        description: description.trim(),
        context: context.trim(),
        placement,
        repo_path: inRepo ? repo.trim() : null,
        slug: inPlace ? null : slug.trim() || null,
        folder_path: inPlace ? folder.trim() : null,
        mode,
      }),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      qc.invalidateQueries({ queryKey: ["projects-overview"] });
      onClose();
      setName("");
      setDescription("");
      setContext("");
      setSlug("");
      setFolder("");
      navigate(`/p/${p.id}`);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (projectName && !create.isPending) create.mutate();
  };

  return (
    <Sheet open={open} onClose={onClose} label="New project" className="max-w-[880px] overflow-hidden">
      <div className="flex flex-wrap">
        <form onSubmit={submit} className="flex min-w-0 flex-[999_1_420px] flex-col gap-5 p-8">
          <div className="flex items-start">
            <h2 className="font-display text-[28px] font-normal tracking-tight">New project</h2>
            <Button
              variant="ghost"
              size="icon"
              className="-mt-1 -mr-2 ml-auto"
              aria-label="Close"
              onClick={onClose}
            >
              <CloseIcon />
            </Button>
          </div>

          <div className="flex flex-col gap-2">
            <label htmlFor="np-name" className="text-[12.5px] text-ros-muted">
              Name
            </label>
            <input
              id="np-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={120}
              required={!inPlace}
              placeholder={inPlace ? baseName(folder) : ""}
              className="h-11 rounded-xl border border-ros-line bg-ros-bg px-3.5 text-[16px] outline-none focus:border-ros-line2"
            />
          </div>

          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 text-[12.5px] text-ros-muted">Where it lives</legend>
            <div className="grid grid-cols-3 gap-2.5">
              <Place
                on={inPlace}
                onClick={() => setPlacement("folder")}
                icon={<FolderOpenIcon size={20} />}
                title="Open a folder"
                hint="Edit your files"
              />
              <Place
                on={placement === "own"}
                onClick={() => setPlacement("own")}
                icon={<FolderIcon size={20} />}
                title="Its own folder"
                hint={settings ? `In ${settings.projects_dir}` : ""}
              />
              <Place
                on={inRepo}
                onClick={() => setPlacement("repo")}
                icon={<BranchIcon size={20} />}
                title="Inside a repo"
                hint="Code on branches"
              />
            </div>
          </fieldset>

          {inPlace && (
            <div className="flex flex-col gap-2">
              <label htmlFor="np-folder" className="text-[12.5px] text-ros-muted">
                Folder
              </label>
              <input
                id="np-folder"
                value={folder}
                onChange={(e) => setFolder(e.target.value)}
                placeholder="/Users/you/Documents/my-project"
                className="h-11 rounded-xl border border-ros-line bg-ros-bg px-3.5 font-code text-[13px] outline-none focus:border-ros-line2"
              />
              <p className="text-[12.5px] leading-relaxed text-ros-muted">
                Agents read and write the files in this folder. By default they may write anywhere in it;
                narrow that in Settings → Permissions (repo.write). Code changes are checked before they are
                written. Nothing is committed.
              </p>
            </div>
          )}

          {inRepo && (
            <div className="flex flex-col gap-2">
              <label htmlFor="np-repo" className="text-[12.5px] text-ros-muted">
                Repository
              </label>
              <input
                id="np-repo"
                value={repo}
                onChange={(e) => setRepo(e.target.value)}
                list="np-repos"
                placeholder="/Users/you/code/my-repo"
                className="h-11 rounded-xl border border-ros-line bg-ros-bg px-3.5 font-code text-[13px] outline-none focus:border-ros-line2"
              />
              <datalist id="np-repos">
                {knownRepos.map((r) => (
                  <option key={r} value={r} />
                ))}
              </datalist>
            </div>
          )}

          <div className="flex flex-col gap-2">
            <label htmlFor="np-desc" className="text-[12.5px] text-ros-muted">
              What it's about
            </label>
            <textarea
              id="np-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={2}
              maxLength={2000}
              className="resize-y rounded-xl border border-ros-line bg-ros-bg px-3.5 py-2.5 leading-relaxed outline-none focus:border-ros-line2"
            />
          </div>

          <details className="rounded-xl border border-ros-line px-3.5 py-1">
            <summary className="flex min-h-10 cursor-pointer items-center text-[13px] text-ros-muted select-none hover:text-ros-ink">
              Project context
            </summary>
            <div className="flex flex-col gap-2 pt-1 pb-3">
              <label htmlFor="np-context" className="text-[12.5px] text-ros-muted">
                Saved as confirmed memory that every agent sees
              </label>
              <textarea
                id="np-context"
                value={context}
                onChange={(e) => setContext(e.target.value)}
                rows={4}
                maxLength={20000}
                className="resize-y rounded-xl border border-ros-line bg-ros-bg px-3.5 py-2.5 leading-relaxed outline-none focus:border-ros-line2"
              />
            </div>
          </details>

          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 text-[12.5px] text-ros-muted">Runs on</legend>
            <div className="grid grid-cols-2 gap-2.5">
              <Place
                on={mode === "subscription"}
                onClick={() => setRunsOn("subscription")}
                disabled={!readyClis.length}
                icon={<span aria-hidden="true">●</span>}
                title="Your subscriptions"
                hint={readyClis.length ? readyClis.join(", ") : "Set up a CLI on the Projects page first"}
              />
              <Place
                on={mode === "mock"}
                onClick={() => setRunsOn("mock")}
                icon={<span aria-hidden="true">○</span>}
                title="Mock"
                hint="Simulated, offline, no account"
              />
            </div>
          </fieldset>

          {settings && (
            <div className="flex flex-col gap-2">
              <span className="text-[12.5px] text-ros-muted">Team</span>
              <div className="flex items-center gap-2.5 rounded-2xl bg-ros-bg px-3.5 py-3">
                {settings.default_team.map((a, i) => (
                  <AgentMark key={a.name} {...agentLook(i)} size={22} />
                ))}
                <span className="truncate">{settings.default_team.map((a) => a.name).join(", ")}</span>
              </div>
            </div>
          )}

          {create.error && (
            <p role="alert" className="text-[13px] text-[var(--ros-agent-4)]">
              {(create.error as Error).message}
            </p>
          )}
          <div className="mt-1 flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              disabled={!projectName || create.isPending || preview?.ok === false}
            >
              Create
            </Button>
          </div>
        </form>

        <aside
          aria-label="Folder preview"
          className="flex-[1_1_280px] border-l border-ros-line bg-ros-bg px-7 py-8 sm:max-w-[340px]"
        >
          <div className="text-[12.5px] text-ros-muted">On your Mac</div>
          {preview?.ok ? (
            <pre
              data-testid="folder-tree"
              className="mt-3.5 font-code text-[12.5px] leading-[1.9] break-all whitespace-pre-wrap"
            >
              {tree(preview, placement).join("\n")}
            </pre>
          ) : preview && !preview.ok ? (
            <p role="status" className="mt-3.5 text-[13px] leading-relaxed text-ros-muted">
              {preview.error}
            </p>
          ) : null}
          {!inPlace && (
            <div className="mt-6 flex flex-col gap-2">
              <label htmlFor="np-slug" className="text-[12.5px] text-ros-muted">
                Folder name
              </label>
              <input
                id="np-slug"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                placeholder={preview?.ok ? (preview.slug ?? "") : ""}
                maxLength={60}
                className="h-10 rounded-xl border border-ros-line bg-ros-card px-3 font-code text-[12.5px] outline-none focus:border-ros-line2"
              />
            </div>
          )}
        </aside>
      </div>
    </Sheet>
  );
}
