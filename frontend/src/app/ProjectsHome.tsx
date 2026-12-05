import { Link } from "react-router";
import { agentLook } from "@/lib/agentLook";
import { useAgents, useProjects } from "@/lib/queries";
import type { Project } from "@/lib/types";
import { AgentMark } from "@/ui/AgentMark";
import { BrandMark } from "@/ui/BrandMark";
import { ButtonLink } from "@/ui/Button";
import { BranchIcon, FolderIcon } from "@/ui/icons";
import { ThemeToggle } from "@/ui/ThemeToggle";

function ProjectCard({ p, index }: { p: Project; index: number }) {
  const { data: agents } = useAgents(p.id);
  const Icon = p.folder?.placement === "repo" ? BranchIcon : FolderIcon;
  return (
    <Link
      to={`/next/p/${p.id}`}
      data-testid="project-card"
      className="ros-in block rounded-[22px] bg-ros-card p-5 shadow-ros transition-transform hover:-translate-y-1"
      style={{ animationDelay: `${0.06 * index}s` }}
    >
      <div className="font-display text-[21px] leading-tight">{p.name}</div>
      {p.folder && (
        <div className="mt-1.5 flex items-center gap-1.5 font-code text-xs text-ros-muted">
          <Icon size={13} className="shrink-0" />
          <span className="truncate" title={p.folder.path}>
            {p.folder.display}
          </span>
        </div>
      )}
      <div className="mt-4 flex items-center gap-1">
        {(agents ?? [])
          .filter((a) => a.enabled)
          .map((a) => (
            <AgentMark
              key={a.id}
              {...agentLook(a.position)}
              size={22}
              label={a.name}
              status={a.status === "working" ? "working" : "idle"}
            />
          ))}
      </div>
    </Link>
  );
}

export function ProjectsHome() {
  const { data: projects, error } = useProjects();
  return (
    <div className="mx-auto max-w-[1180px] px-6 py-7 sm:px-10">
      <header className="flex items-center gap-3">
        <BrandMark size={24} />
        <span className="font-semibold tracking-tight">ResearchOS</span>
        <ButtonLink to="/" variant="ghost" size="sm" className="ml-auto">
          Classic view
        </ButtonLink>
        <ThemeToggle />
      </header>
      <h1 className="ros-in mt-14 font-display text-[44px] leading-none font-normal tracking-tight">
        Projects
      </h1>
      {error && <p className="mt-6 text-ros-muted">Cannot reach the backend.</p>}
      <div className="mt-10 grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-6">
        {projects?.map((p, i) => (
          <ProjectCard key={p.id} p={p} index={i} />
        ))}
      </div>
    </div>
  );
}
