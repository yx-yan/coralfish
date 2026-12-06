import { useState } from "react";
import { Link } from "react-router";
import { agentLook } from "@/lib/agentLook";
import { useOverview, useProjects } from "@/lib/queries";
import type { Project, ProjectOverview } from "@/lib/types";
import { AgentMark, NeedsDot } from "@/ui/AgentMark";
import { BrandMark } from "@/ui/BrandMark";
import { Button } from "@/ui/Button";
import { BranchIcon, FolderOpenIcon, FolderIcon } from "@/ui/icons";
import { ThemeToggle } from "@/ui/ThemeToggle";
import { CanvasThumb } from "./CanvasThumb";
import { EnginesSheet, GetStarted } from "./GetStarted";
import { NewProjectSheet } from "./NewProjectSheet";
import { projectStatus } from "./projectStatus";

function ProjectCard({ p, o, index }: { p: Project; o: ProjectOverview | undefined; index: number }) {
  const agents = o?.agents ?? [];
  const Icon =
    p.folder?.placement === "repo"
      ? BranchIcon
      : p.folder?.placement === "folder"
        ? FolderOpenIcon
        : FolderIcon;
  const status = projectStatus(o, p.folder);
  return (
    <Link
      to={`/p/${p.id}`}
      data-testid="project-card"
      className="ros-in block overflow-hidden rounded-[22px] bg-ros-card shadow-ros transition-transform hover:-translate-y-1"
      style={{ animationDelay: `${0.06 * index}s` }}
    >
      <CanvasThumb cards={o?.canvas ?? []} />
      <div className="px-5 pt-4 pb-5">
        <div className="font-display text-[21px] leading-tight">{p.name}</div>
        {p.folder && (
          <div className="mt-1.5 flex items-center gap-1.5 font-code text-xs text-ros-muted">
            <Icon size={13} className="shrink-0" />
            <span className="truncate" title={p.folder.path}>
              {p.folder.display}
            </span>
          </div>
        )}
        <div className="mt-4 flex min-h-[22px] items-center gap-1">
          {agents.map((a) => (
            <AgentMark
              key={a.id}
              {...agentLook(a.position, a.color)}
              size={22}
              label={a.name}
              status={
                o?.needs_you && o.needs_agent_position === a.position
                  ? "needs"
                  : a.status === "working"
                    ? "working"
                    : "idle"
              }
            />
          ))}
          {status && (
            <span
              data-testid="project-status"
              className={
                status.needs
                  ? "ml-auto inline-flex items-center gap-1.5 text-[13px] font-medium"
                  : "ml-auto text-[13px] text-ros-muted"
              }
              style={status.needs ? { color: `var(--ros-agent-${status.needs})` } : undefined}
            >
              {status.needs && <NeedsDot tone={status.needs} />}
              {status.text}
            </span>
          )}
        </div>
      </div>
    </Link>
  );
}

function summary(overview: ProjectOverview[] | undefined): string {
  if (!overview) return "";
  const working = overview.filter((o) =>
    ["running", "waiting_job"].includes(o.workflow?.status ?? ""),
  ).length;
  const needs = overview.filter((o) => o.needs_you > 0).length;
  return [working && `${working} working`, needs && `${needs} need${needs === 1 ? "s" : ""} you`]
    .filter(Boolean)
    .join(" · ");
}

export function ProjectsHome() {
  const { data: projects, error } = useProjects();
  const { data: overview } = useOverview();
  const [sheet, setSheet] = useState(false);
  const [engines, setEngines] = useState(false);
  const byId = Object.fromEntries((overview ?? []).map((o) => [o.id, o]));
  const line = summary(overview);
  return (
    <div className="mx-auto max-w-[1180px] px-6 py-7 sm:px-10">
      <header className="flex items-center gap-3">
        <BrandMark size={24} />
        <span className="font-semibold tracking-tight">Coralfish</span>
        <Button variant="ghost" size="sm" className="ml-auto" onClick={() => setEngines(true)}>
          Engines
        </Button>
        <ThemeToggle />
      </header>
      <h1 className="ros-in mt-14 font-display text-[44px] leading-none font-normal tracking-tight">
        Projects
      </h1>
      <p className="ros-in mt-3 min-h-[22px] text-[15px] text-ros-muted [animation-delay:.05s]">{line}</p>
      {error && <p className="mt-6 text-ros-muted">Cannot reach the backend.</p>}
      <GetStarted projects={projects} onEngines={() => setEngines(true)} />
      <div className="mt-9 grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-6">
        {projects?.map((p, i) => (
          <ProjectCard key={p.id} p={p} o={byId[p.id]} index={i} />
        ))}
        <button
          type="button"
          onClick={() => setSheet(true)}
          className="ros-in flex min-h-[290px] flex-col items-center justify-center gap-3 rounded-[22px] border-[1.5px] border-dashed border-ros-line2 text-[15px] text-ros-muted transition-colors hover:bg-ros-hover"
          style={{ animationDelay: `${0.06 * (projects?.length ?? 0)}s` }}
        >
          <span className="flex h-12 w-12 items-center justify-center rounded-full bg-ros-soft text-[22px] leading-none text-ros-ink">
            +
          </span>
          New project
        </button>
      </div>
      <NewProjectSheet open={sheet} onClose={() => setSheet(false)} />
      <EnginesSheet open={engines} onClose={() => setEngines(false)} />
    </div>
  );
}
