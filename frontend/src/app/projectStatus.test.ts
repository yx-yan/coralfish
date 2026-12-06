import { describe, expect, it } from "vitest";
import type { ProjectFolder, ProjectOverview } from "@/lib/types";
import { projectStatus } from "./projectStatus";

const folder: ProjectFolder = {
  path: "/p",
  display: "~/p",
  placement: "own",
  slug: "p",
  legacy: false,
  exists: true,
};
const ov = (o: Partial<ProjectOverview>): ProjectOverview => ({
  id: "prj_1",
  needs_you: 0,
  needs_agent_position: null,
  needs_agent_color: null,
  workflow: null,
  canvas: [],
  ...o,
});
const wf = (status: NonNullable<ProjectOverview["workflow"]>["status"], has_report = false) => ({
  status,
  at: new Date(Date.now() - 2 * 3600_000).toISOString(),
  has_report,
});

describe("projectStatus", () => {
  it("puts a missing folder first, then what needs the human", () => {
    expect(projectStatus(ov({ needs_you: 2 }), { ...folder, exists: false })).toEqual({
      text: "Folder missing",
      warn: true,
    });
    expect(
      projectStatus(ov({ needs_you: 1, needs_agent_position: 3, workflow: wf("waiting_approval") }), folder),
    ).toEqual({
      text: "1 needs you",
      needs: 4,
    });
  });

  it("describes the latest workflow in a few words", () => {
    expect(projectStatus(ov({}), folder)).toBeNull();
    expect(projectStatus(ov({ workflow: wf("running") }), folder)?.text).toBe("Working");
    expect(projectStatus(ov({ workflow: wf("completed", true) }), folder)?.text).toBe(
      "Report ready · 2h ago",
    );
    expect(projectStatus(ov({ workflow: wf("completed") }), folder)?.text).toBe("Done · 2h ago");
    expect(projectStatus(ov({ workflow: wf("paused") }), folder)?.text).toBe("Paused · 2h ago");
    expect(projectStatus(ov({ workflow: wf("cancelled") }), folder)?.text).toBe("Stopped · 2h ago");
  });
});
