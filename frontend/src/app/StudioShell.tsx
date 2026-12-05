import { Link, useParams } from "react-router";
import { engineLabel } from "@/components/agent";
import { agentLook } from "@/lib/agentLook";
import { useAgents, useProjects } from "@/lib/queries";
import type { Agent, Mode } from "@/lib/types";

const ROLE: Record<Agent["role"], string> = {
  manager: "Manager",
  researcher: "Researcher",
  reviewer: "Reviewer",
  custom: "Agent",
};
import { AgentMark } from "@/ui/AgentMark";
import { BrandMark } from "@/ui/BrandMark";
import { ButtonLink } from "@/ui/Button";
import { ChevronDownIcon } from "@/ui/icons";
import { Peek } from "@/ui/Peek";
import { ThemeToggle } from "@/ui/ThemeToggle";

function AgentRow({ a, mode }: { a: Agent; mode: Mode | undefined }) {
  const look = agentLook(a.position);
  const working = a.status === "working";
  return (
    <li>
      <Peek
        content={
          <>
            <div className="font-medium">{a.name}</div>
            <div className="mt-0.5 text-xs text-ros-muted">{engineLabel(a, mode)}</div>
          </>
        }
      >
        <button
          type="button"
          data-testid="agent-row"
          className="flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-ros-hover"
        >
          <AgentMark {...look} status={working ? "working" : "idle"} />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium">{a.name}</span>
            <span className="block truncate text-[12.5px] text-ros-muted">
              {working ? "Working" : ROLE[a.role]}
            </span>
          </span>
        </button>
      </Peek>
    </li>
  );
}

/** Step 3 of docs/redesign-v2.md: the studio frame with the real agent sidebar. The canvas (step 6)
 * and the conversation drawer (step 5) fill the other two regions later. */
export function StudioShell() {
  const pid = useParams().pid ?? "";
  const { data: projects } = useProjects();
  const project = projects?.find((p) => p.id === pid);
  const { data: agents } = useAgents(pid);
  return (
    <div className="flex h-full min-h-[600px]">
      <aside
        aria-label="Agents"
        className="flex w-[232px] shrink-0 flex-col border-r border-ros-line bg-ros-side px-3 py-4"
      >
        <Link to="/next" aria-label="All projects" className="flex items-center gap-2.5 px-2 pb-5">
          <BrandMark />
          <span className="min-w-0 flex-1 truncate font-display text-[17px]">{project?.name ?? ""}</span>
          <ChevronDownIcon size={14} className="shrink-0 text-ros-muted" />
        </Link>
        <ul className="flex flex-col gap-0.5">
          {(agents ?? [])
            .filter((a) => a.enabled)
            .map((a) => (
              <AgentRow key={a.id} a={a} mode={project?.mode} />
            ))}
        </ul>
        <div className="mt-auto flex items-center gap-1 px-1">
          <ButtonLink to={`/p/${pid}/chat`} variant="ghost" size="sm">
            Classic view
          </ButtonLink>
          <ThemeToggle className="ml-auto" />
        </div>
      </aside>
      <main aria-label="Canvas" className="ros-grid relative min-w-0 flex-1" />
      <section
        aria-label="Conversation"
        className="hidden w-[360px] shrink-0 border-l border-ros-line bg-ros-side lg:block"
      />
    </div>
  );
}
