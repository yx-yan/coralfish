import { useQuery } from "@tanstack/react-query";
import { ChevronRight, File, Folder } from "lucide-react";
import { Markdown } from "@/components/Markdown";
import { Empty, ErrorNote } from "@/components/ui/page";
import { api, p } from "@/lib/api";
import type { RepoEntry } from "@/lib/types";
import { useViewParams, type ViewParams } from "@/lib/viewParams";
import { bytes, cn } from "@/lib/utils";

/** Read-only browser for the project's attached git repository. */
export function RepoBrowser({
  pid,
  repoPath,
  nav,
}: {
  pid: string;
  repoPath: string;
  /** Shared with the Files view (local inside a sheet); the URL when absent. */
  nav?: ViewParams;
}) {
  const own = useViewParams(false);
  const [params, setParams] = nav ?? own;
  const dir = params.get("dir") ?? "";
  const selected = params.get("path");
  const go = (next: { dir?: string; path?: string }) =>
    setParams({
      view: "repo",
      ...(next.dir ? { dir: next.dir } : {}),
      ...(next.path ? { path: next.path } : {}),
    });
  const listing = useQuery({
    queryKey: ["repo", pid, "list", dir],
    queryFn: () =>
      api.get<{ entries: RepoEntry[]; truncated: boolean }>(
        p(pid, `/repo/list?path=${encodeURIComponent(dir)}`),
      ),
  });
  const content = useQuery({
    queryKey: ["repo", pid, "content", selected],
    queryFn: () =>
      api.get<{ text: string; truncated: boolean }>(
        p(pid, `/repo/content?path=${encodeURIComponent(selected!)}`),
      ),
    enabled: !!selected,
  });
  const crumbs = dir ? dir.split("/") : [];
  const name = repoPath.split("/").at(-1);

  return (
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <div className="max-h-60 shrink-0 overflow-y-auto border-b border-zinc-200 py-2 text-sm md:max-h-none md:w-80 md:border-r md:border-b-0 dark:border-zinc-800">
        <nav className="flex flex-wrap items-center gap-0.5 px-3 pb-2 text-xs" aria-label="Repository path">
          <button type="button" className="font-medium hover:underline" onClick={() => go({})}>
            {name}
          </button>
          {crumbs.map((c, i) => (
            <span key={i} className="flex items-center gap-0.5">
              <ChevronRight className="h-3 w-3 text-zinc-400" />
              <button
                type="button"
                className="hover:underline"
                onClick={() => go({ dir: crumbs.slice(0, i + 1).join("/") })}
              >
                {c}
              </button>
            </span>
          ))}
        </nav>
        <ErrorNote error={listing.error} />
        <ul aria-label="Repository files">
          {listing.data?.entries.map((e) => {
            const label = e.path.split("/").at(-1);
            return (
              <li key={e.path}>
                <button
                  type="button"
                  onClick={() => (e.type === "dir" ? go({ dir: e.path }) : go({ dir, path: e.path }))}
                  className={cn(
                    "flex w-full items-center gap-1.5 px-3 py-1 text-left hover:bg-zinc-100 dark:hover:bg-zinc-900",
                    selected === e.path &&
                      "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/10 dark:text-indigo-300",
                  )}
                >
                  {e.type === "dir" ? (
                    <Folder className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
                  ) : (
                    <File className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                  )}
                  <span className="truncate">
                    {label}
                    {e.type === "dir" && "/"}
                  </span>
                  {e.type === "file" && (
                    <span className="ml-auto shrink-0 text-[10px] text-zinc-400">{bytes(e.size)}</span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
        {listing.data?.truncated && (
          <p className="px-3 pt-2 text-xs text-zinc-500">More entries not shown.</p>
        )}
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto">
        {!selected ? (
          <Empty>Select a file to preview it. The repository is read-only.</Empty>
        ) : (
          <div>
            <div className="border-b border-zinc-200 px-4 py-2 text-xs dark:border-zinc-800">
              <code className="truncate">{selected}</code>
            </div>
            <div className="p-4 sm:p-6">
              <ErrorNote error={content.error} />
              {content.data &&
                (selected.endsWith(".md") ? (
                  <Markdown className="prose-base">{content.data.text}</Markdown>
                ) : (
                  <pre className="overflow-x-auto rounded-md bg-zinc-50 p-3 text-xs dark:bg-zinc-900">
                    {content.data.text}
                  </pre>
                ))}
              {content.data?.truncated && <p className="mt-2 text-xs text-zinc-500">Preview truncated.</p>}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
