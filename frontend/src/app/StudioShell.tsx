import { useState } from "react";
import { useParams } from "react-router";
import { useProjectEvents } from "@/lib/events";
import type { Agent } from "@/lib/types";
import { AgentSheet } from "./agents/AgentSheet";
import { CodeSheet } from "./code/CodeSheet";
import { FilesSheet } from "./files/FilesSheet";
import { ProjectSettingsSheet } from "./settings/ProjectSettingsSheet";
import { useAgentStatus, useAgents, useMessages, useProjects } from "@/lib/queries";
import { Canvas } from "./canvas/Canvas";
import { AgentSidebar } from "./studio/AgentSidebar";
import { Drawer } from "./studio/Drawer";

/** The project studio (docs/redesign-v2.md): agent sidebar with three status levels, the canvas (step
 * 6) and the conversation drawer with the team thread and one thread per agent. */
export function StudioShell() {
  const pid = useParams().pid ?? "";
  useProjectEvents(pid);
  const { data: projects } = useProjects();
  const project = projects?.find((p) => p.id === pid);
  const { data: allAgents } = useAgents(pid);
  const { data: status } = useAgentStatus(pid);
  const { data: messages } = useMessages(pid);
  const agents = (allAgents ?? []).filter((a) => a.enabled);
  const [picked, setPicked] = useState("team");
  const thread = picked === "team" || agents.some((a) => a.id === picked) ? picked : "team";
  // The Agent sheet: closed, a new agent (null) or one agent.
  const [sheet, setSheet] = useState<{ agent: Agent | null } | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  // The Files sheet: closed (undefined), the folder (null) or one file.
  const [file, setFile] = useState<string | null | undefined>(undefined);
  const [codeOpen, setCodeOpen] = useState(false);
  const [jumpTo, setJumpTo] = useState<{ ref: string; at: number } | null>(null);
  const showWaiting = () => {
    const ref = status?.find((s) => s.status === "needs" && s.focus)?.focus;
    if (ref) setJumpTo({ ref, at: Date.now() });
  };
  return (
    <div className="flex h-full min-h-[600px]">
      <AgentSidebar
        pid={pid}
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
        messages={messages}
        onShowWaiting={showWaiting}
      />
      <AgentSheet
        pid={pid}
        open={sheet !== null}
        // The latest copy, so a model switched in the drawer shows in an open sheet.
        agent={sheet?.agent ? (agents.find((a) => a.id === sheet.agent?.id) ?? sheet.agent) : null}
        onClose={() => setSheet(null)}
      />
      <ProjectSettingsSheet open={settingsOpen} onClose={() => setSettingsOpen(false)} />
      <FilesSheet path={file} onClose={() => setFile(undefined)} />
      <CodeSheet open={codeOpen} onClose={() => setCodeOpen(false)} />
    </div>
  );
}
