import { lazy, Suspense, useState } from "react";
import { useParams, useSearchParams } from "react-router";
import { useProjectAttention } from "@/app/useProjectAttention";
import { useProjectEvents } from "@/lib/events";
import { useAgentStatus, useAgents, useProjects } from "@/lib/queries";
import type { Agent } from "@/lib/types";
import { useWide } from "@/lib/useWide";
import { Sheet } from "@/ui/Sheet";
import { Canvas } from "./canvas/Canvas";
import { CardList } from "./canvas/CardList";
import { AgentSidebar } from "./studio/AgentSidebar";
import { Drawer } from "./studio/Drawer";
import { MobileStrip } from "./studio/MobileStrip";

const AgentSheet = lazy(() => import("./agents/AgentSheet").then((m) => ({ default: m.AgentSheet })));
const ProjectSettingsSheet = lazy(() =>
  import("./settings/ProjectSettingsSheet").then((m) => ({ default: m.ProjectSettingsSheet })),
);
const Files = lazy(() => import("./panels/Files").then((m) => ({ default: m.FilesPanel })));
const Code = lazy(() => import("./panels/Code").then((m) => ({ default: m.CodePanel })));

/** The project studio (docs/redesign-v2.md): agent sidebar, canvas and conversation drawer. */
export function StudioShell() {
  const pid = useParams().pid ?? "";
  useProjectEvents(pid);
  useProjectAttention(pid);
  const { data: projects } = useProjects();
  const project = projects?.find((p) => p.id === pid);
  const { data: allAgents } = useAgents(pid);
  const { data: status } = useAgentStatus(pid);
  const agents = (allAgents ?? []).filter((a) => a.enabled);
  const [picked, setPicked] = useState("team");
  const thread = picked === "team" || agents.some((a) => a.id === picked) ? picked : "team";
  const [sheet, setSheet] = useState<{ agent: Agent | null } | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [params, setParams] = useSearchParams();
  const file = params.has("file") ? params.get("file") || null : undefined;
  const setFile = (f: string | null | undefined) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (f === undefined) next.delete("file");
        else next.set("file", f ?? "");
        return next;
      },
      { replace: true },
    );
  const [codeOpen, setCodeOpen] = useState(false);
  const [jumpTo, setJumpTo] = useState<{ ref: string; at: number } | null>(null);
  const wide = useWide();
  const [talk, setTalk] = useState(false);
  const showWaiting = () => {
    const ref = status?.find((s) => s.status === "needs" && s.focus)?.focus;
    if (ref) setJumpTo({ ref, at: Date.now() });
    setTalk(false);
  };
  const openThread = (t: string) => {
    setPicked(t);
    setTalk(true);
  };
  const needs = (status ?? []).filter((s) => s.status === "needs").length;
  const sheets = (
    <Suspense fallback={null}>
      {sheet !== null && (
        <AgentSheet
          pid={pid}
          open
          agent={sheet.agent ? (agents.find((a) => a.id === sheet.agent?.id) ?? sheet.agent) : null}
          onClose={() => setSheet(null)}
        />
      )}
      {settingsOpen && <ProjectSettingsSheet open onClose={() => setSettingsOpen(false)} />}
      <Sheet
        open={file !== undefined}
        onClose={() => setFile(undefined)}
        label="Files"
        title="Files"
        className="max-w-5xl"
      >
        {file !== undefined && <Files initialPath={file ?? undefined} />}
      </Sheet>
      <Sheet
        open={codeOpen}
        onClose={() => setCodeOpen(false)}
        label="Code & runs"
        title="Code & runs"
        subtitle="Branches written by coding tasks, tests run by Coralfish, and sandboxed experiments."
        className="max-w-5xl"
      >
        {codeOpen && <Code />}
      </Sheet>
    </Suspense>
  );

  if (!wide)
    return (
      <div className="flex h-dvh flex-col">
        <MobileStrip
          projectName={project?.name ?? ""}
          agents={agents}
          status={status}
          onThread={openThread}
          onNewAgent={() => setSheet({ agent: null })}
          onFiles={() => setFile(null)}
          onCode={() => setCodeOpen(true)}
          onSettings={() => setSettingsOpen(true)}
        />
        <CardList
          pid={pid}
          agents={agents}
          jumpTo={jumpTo}
          onAsk={openThread}
          onOpenFile={setFile}
          onOpenRuns={() => setCodeOpen(true)}
        />
        <div className="pointer-events-none fixed inset-x-0 bottom-0 flex justify-center p-4">
          <button
            type="button"
            onClick={() => openThread("team")}
            className="pointer-events-auto flex min-h-12 w-full max-w-md items-center gap-2 rounded-full border border-ros-line bg-ros-card px-5 text-left text-ros-muted shadow-ros"
          >
            <span className="flex-1 truncate">Message the team</span>
            {needs > 0 && <span className="text-[13px] font-medium text-ros-ink">{needs} waiting</span>}
          </button>
        </div>
        <Sheet open={talk} onClose={() => setTalk(false)} label="Conversation" placement="bottom">
          <Drawer
            pid={pid}
            mode={project?.mode}
            thread={thread}
            onThread={setPicked}
            agents={agents}
            status={status}
            onShowWaiting={showWaiting}
            onClose={() => setTalk(false)}
          />
        </Sheet>
        {sheets}
      </div>
    );

  return (
    <div className="flex h-full min-h-[600px]">
      <AgentSidebar
        projectName={project?.name ?? ""}
        mode={project?.mode}
        agents={agents}
        status={status}
        thread={thread}
        onThread={setPicked}
        onEdit={(agent) => setSheet({ agent })}
        onSettings={() => setSettingsOpen(true)}
        onFiles={() => setFile(null)}
        onCode={() => setCodeOpen(true)}
      />
      <Canvas
        pid={pid}
        folder={project?.folder}
        agents={agents}
        status={status}
        jumpTo={jumpTo}
        onAsk={setPicked}
        onOpenFile={setFile}
        onOpenRuns={() => setCodeOpen(true)}
      />
      <Drawer
        pid={pid}
        mode={project?.mode}
        thread={thread}
        onThread={setPicked}
        agents={agents}
        status={status}
        onShowWaiting={showWaiting}
      />
      {sheets}
    </div>
  );
}
