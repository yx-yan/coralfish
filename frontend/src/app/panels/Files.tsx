import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, File, Folder, Trash2, Upload } from "@/ui/icons";
import { useRef, useState } from "react";
import { Markdown } from "@/components/Markdown";
import { RepoBrowser } from "@/components/RepoBrowser";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import { Empty, ErrorNote } from "@/components/ui/page";
import { api, p } from "@/lib/api";
import { usePid, useProject } from "@/lib/project";
import { useFiles } from "@/lib/queries";
import { bytes, cn, timeAgo, treeOrder } from "@/lib/utils";
import { useViewParams } from "@/lib/viewParams";

const FOLDERS = [
  "context",
  "literature",
  "data",
  "code",
  "experiments",
  "figures",
  "reports",
  "documents",
  "decisions",
];

/** The Files sheet's body: workspace tree, preview, upload, download, delete, and the read-only repository.
 * The selection lives in local state (opened at `initialPath`). */
export function FilesPanel({ initialPath }: { initialPath?: string }) {
  const pid = usePid();
  const qc = useQueryClient();
  const { data: files } = useFiles(pid);
  const repoPath = useProject()?.repo_path ?? null;
  const nav = useViewParams(initialPath ? { path: initialPath } : undefined);
  const [params, setParams] = nav;
  const showRepo = params.get("view") === "repo" && !!repoPath;
  const selected = showRepo ? null : params.get("path");
  const [folder, setFolder] = useState("context");
  const input = useRef<HTMLInputElement>(null);
  const content = useQuery({
    queryKey: ["files", pid, selected],
    queryFn: () =>
      api.get<{
        path: string;
        text: string | null;
        binary: boolean;
        truncated?: boolean;
        extracted?: boolean;
      }>(p(pid, `/files/content?path=${encodeURIComponent(selected!)}`)),
    enabled: !!selected,
  });
  const upload = useMutation({
    mutationFn: (f: globalThis.File) => {
      const fd = new FormData();
      fd.append("file", f);
      fd.append("folder", folder);
      return api.post<{ path: string }>(p(pid, "/files"), fd);
    },
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["files", pid] });
      setParams({ path: r.path });
    },
  });
  const del = useMutation({
    mutationFn: (path: string) => api.del(p(pid, `/files?path=${encodeURIComponent(path)}`)),
    onSuccess: () => {
      setParams({});
      qc.invalidateQueries({ queryKey: ["files", pid] });
    },
  });

  const description = showRepo
    ? "The attached repository, read-only. Agents see the same files: what git shows, minus .git and secrets."
    : "Each project has its own workspace. Agents can only reach files inside it; writes to documents/ need approval.";
  const actions = !showRepo && (
    <>
      <Select
        value={folder}
        onChange={(e) => setFolder(e.target.value)}
        aria-label="Upload folder"
        className="w-32"
      >
        {FOLDERS.map((f) => (
          <option key={f}>{f}</option>
        ))}
      </Select>
      <input
        ref={input}
        type="file"
        aria-label="File to upload"
        className="hidden"
        onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])}
      />
      <Button size="sm" onClick={() => input.current?.click()} disabled={upload.isPending}>
        <Upload className="h-3.5 w-3.5" /> Upload
      </Button>
    </>
  );

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center gap-2 px-4 pb-3 sm:px-6">
        <p className="mr-auto min-w-0 text-xs text-ros-muted">{description}</p>
        {actions}
      </div>
      {repoPath && (
        <div className="flex gap-1 px-4 pb-2 sm:px-6" role="tablist" aria-label="File source">
          {[
            { id: "workspace", label: "Workspace" },
            { id: "repo", label: "Repository" },
          ].map((t) => {
            const active = (t.id === "repo") === showRepo;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setParams(t.id === "repo" ? { view: "repo" } : {})}
                className={cn(
                  "rounded-md px-2.5 py-1 text-xs font-medium",
                  active
                    ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                    : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-900",
                )}
              >
                {t.label}
              </button>
            );
          })}
        </div>
      )}
      {showRepo && repoPath ? (
        <RepoBrowser pid={pid} repoPath={repoPath} nav={nav} />
      ) : (
        <>
          <div className="px-4 sm:px-6">
            <ErrorNote error={upload.error ?? del.error} />
          </div>
          <div className="flex min-h-0 flex-1 flex-col md:flex-row">
            <ul
              className="max-h-60 shrink-0 overflow-y-auto border-b border-zinc-200 py-2 text-sm md:max-h-none md:w-80 md:border-r md:border-b-0 dark:border-zinc-800"
              aria-label="Files"
            >
              {treeOrder(files ?? []).map((f) => {
                const depth = f.path.split("/").length - 1;
                const name = f.path.split("/").at(-1);
                return (
                  <li key={f.path}>
                    {f.type === "dir" ? (
                      <div
                        className="flex items-center gap-1.5 px-3 py-1 text-xs font-medium text-zinc-500"
                        style={{ paddingLeft: 12 + depth * 14 }}
                      >
                        <Folder className="h-3.5 w-3.5" /> {name}/
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setParams({ path: f.path })}
                        className={cn(
                          "flex w-full items-center gap-1.5 px-3 py-1 text-left hover:bg-zinc-100 dark:hover:bg-zinc-900",
                          selected === f.path &&
                            "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300",
                        )}
                        style={{ paddingLeft: 12 + depth * 14 }}
                      >
                        <File className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                        <span className="truncate">{name}</span>
                        <span className="ml-auto shrink-0 text-[10px] text-zinc-400">{bytes(f.size)}</span>
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
            <div className="min-w-0 flex-1 overflow-y-auto">
              {!selected ? (
                <Empty>Select a file to preview it.</Empty>
              ) : (
                <div>
                  <div className="flex items-center gap-2 border-b border-zinc-200 px-4 py-2 text-xs dark:border-zinc-800">
                    <code className="truncate">{selected}</code>
                    <span className="text-zinc-400">
                      {timeAgo(files?.find((f) => f.path === selected)?.modified)}
                    </span>
                    <a className="ml-auto" href={p(pid, `/files/raw?path=${encodeURIComponent(selected)}`)}>
                      <Button size="sm" variant="ghost">
                        <Download className="h-3.5 w-3.5" /> Download
                      </Button>
                    </a>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="text-red-600"
                      onClick={() => confirm(`Delete ${selected}?`) && del.mutate(selected)}
                    >
                      <Trash2 className="h-3.5 w-3.5" /> Delete
                    </Button>
                  </div>
                  <div className="p-4 sm:p-6">
                    <ErrorNote error={content.error} />
                    {content.data?.binary && <Empty>Binary file. Download it to view.</Empty>}
                    {content.data?.extracted && (
                      <p className="mb-3 text-xs text-ros-muted" data-testid="pdf-note">
                        Text extracted from the PDF, as agents read it. Download it for the original layout.
                      </p>
                    )}
                    {content.data?.text !== null &&
                      content.data?.text !== undefined &&
                      (selected.endsWith(".md") ? (
                        <Markdown className="prose-base">{content.data.text}</Markdown>
                      ) : (
                        <pre className="overflow-x-auto rounded-md bg-zinc-50 p-3 text-xs dark:bg-zinc-900">
                          {content.data.text}
                        </pre>
                      ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
