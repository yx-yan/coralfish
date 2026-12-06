import { type AgentTone, agentLook } from "@/lib/agentLook";
import type { ProjectFolder, ProjectOverview } from "@/lib/types";
import { timeAgo } from "@/lib/utils";

export type StatusLine = { text: string; needs?: AgentTone; warn?: boolean };

/** The one phrase a project card shows (docs/redesign-v2.md: "1 needs you", "Report ready · 2h ago"). */
export function projectStatus(
  o: ProjectOverview | undefined,
  folder: ProjectFolder | undefined,
): StatusLine | null {
  if (folder && !folder.exists) return { text: "Folder missing", warn: true };
  if (o?.needs_you)
    return {
      text: `${o.needs_you} needs you`,
      needs: agentLook(o.needs_agent_position ?? 0, o.needs_agent_color).tone,
    };
  const w = o?.workflow;
  if (!w) return null;
  const ago = timeAgo(w.at);
  switch (w.status) {
    case "running":
      return { text: "Working" };
    case "waiting_job":
      return { text: "Running an experiment" };
    case "completed":
      return { text: `${w.has_report ? "Report ready" : "Done"} · ${ago}` };
    case "paused":
      return { text: `Paused · ${ago}` };
    case "failed":
    case "cancelled":
      return { text: `Stopped · ${ago}` };
    default:
      return { text: "Waiting" };
  }
}
