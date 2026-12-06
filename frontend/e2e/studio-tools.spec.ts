import { expect, test } from "@playwright/test";

// Step 10b-1 of docs/redesign-v2.md: Manual Chat, the task list and the file viewer in the studio.
const GOAL = "Design a reinforcement learning framework for EV aggregators.";
const PLAN = {
  summary: "two steps",
  tasks: [
    {
      key: "T1",
      title: "Survey approaches",
      description: "List candidate methods.",
      assignee: "researcher",
      priority: "high",
      depends_on: [],
      acceptance_criteria: ["at least two methods"],
    },
    {
      key: "T2",
      title: "Design the framework",
      description: "Use the survey.",
      assignee: "engineer",
      priority: "medium",
      depends_on: ["T1"],
      acceptance_criteria: ["one design"],
    },
  ],
};
const PLAN_REPLY = "Plan: survey, then design.\n\n```json\n" + JSON.stringify(PLAN) + "\n```";

test("files: upload from the sidebar, open a file card, tasks in settings", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Tools study" } })).json();
  const pid = project.id as string;
  await page.goto(`/next/p/${pid}`);

  // Upload into the workspace from the Files sheet; the URL of the studio stays the same.
  await page.getByRole("button", { name: "Files", exact: true }).click();
  const files = page.getByRole("dialog", { name: "Files" });
  await files.getByLabel("File to upload").setInputFiles({
    name: "notes.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Field notes\n\nCharging peaks at 19:00."),
  });
  await expect(files).toContainText("Charging peaks at 19:00.");
  await expect(page).toHaveURL(new RegExp(`/next/p/${pid}$`));
  await page.keyboard.press("Escape");
  await expect(files).toBeHidden();

  // A workflow writes a file; its card opens the sheet at that file.
  const drawer = page.getByRole("region", { name: "Conversation" });
  await drawer.getByRole("button", { name: "Goal" }).click();
  await drawer.getByLabel("Message the team").fill(GOAL);
  await drawer.getByRole("button", { name: "Send" }).click();
  const canvas = page.getByTestId("canvas");
  const approval = canvas.locator('[data-kind="approval"]').first();
  await expect(approval).toBeVisible({ timeout: 20_000 });
  await approval.getByRole("button", { name: "Approve" }).click();
  const fileCard = canvas.locator('[data-kind="file"]').first();
  await expect(fileCard).toBeVisible({ timeout: 20_000 });
  await fileCard.getByRole("button", { name: "Open" }).click();
  await expect(files).toBeVisible();
  await expect(files.getByRole("button", { name: "Delete" })).toBeVisible();
  await page.keyboard.press("Escape");

  // Project settings → Tasks: one row per task; a row opens the task detail in place.
  await page.getByRole("button", { name: "Project settings" }).click();
  const sheet = page.getByRole("dialog", { name: "Project settings" });
  await sheet
    .getByRole("navigation", { name: "Settings sections" })
    .getByRole("button", { name: "Tasks" })
    .click();
  const rows = sheet.getByTestId("task-row");
  await expect(rows.first()).toBeVisible();
  await rows.first().click();
  await expect(sheet.getByRole("region", { name: /^Task T\d+/ })).toContainText("Acceptance criteria");
  await sheet.getByRole("button", { name: "← All tasks" }).click();
  await expect(rows.first()).toBeVisible();
});

test("manual chat: relay the prompt from the drawer, the workflow continues", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Manual studio" } })).json();
  const pid = project.id as string;
  await request.patch(`/api/projects/${pid}`, { data: { mode: "manual" } });
  await request.post(`/api/projects/${pid}/messages`, { data: { content: GOAL, mode: "goal" } });
  await page.goto(`/next/p/${pid}`);

  const strip = page.getByTestId("manual-strip");
  await expect(strip).toContainText("1 prompt to relay by hand", { timeout: 20_000 });
  await strip.getByRole("button", { name: "Open" }).click();
  const sheet = page.getByRole("dialog", { name: "Manual Chat" });
  const req = sheet.getByTestId("manual-request");
  await expect(req).toHaveCount(1);
  await expect(req.getByRole("button", { name: "Copy prompt" })).toBeVisible();
  await req.getByText(/Show prompt/).click();
  await expect(req).toContainText("JSON schema for this reply (plan)");
  await req.getByLabel("Reply").fill(PLAN_REPLY);
  await req.getByRole("button", { name: "Import reply" }).click();

  // The plan creates the tasks; the first task's prompt now waits in the same sheet.
  await expect(sheet.getByTestId("manual-request")).toContainText(
    "JSON schema for this reply (execute_task)",
  );
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("canvas").locator('[data-kind="task"]')).toHaveCount(2);
});
