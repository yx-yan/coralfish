import { useState } from "react";
import { useParams } from "react-router";
import { useProjectEvents } from "@/lib/events";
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
      />
      <Canvas
        pid={pid}
        folder={project?.folder}
        agents={agents}
        status={status}
        jumpTo={jumpTo}
        onAsk={setPicked}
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
    </div>
  );
}
