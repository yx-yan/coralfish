import { expect, test } from "@playwright/test";

const PLAN_REPLY = `Plan: survey, then design.

\`\`\`json
${JSON.stringify({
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
})}
\`\`\``;

test("manual chat: copy the prompt, import the answer, the workflow continues", async ({ page, request }) => {
  // A separate project, so the Mock-mode tests keep the demo project to themselves.
  const created = await request.post("/api/projects", { data: { name: "Manual E2E" } });
  const { id } = await created.json();
  await page.goto(`/next/p/${id}`);

  // Project settings → General: switch to Manual Chat.
  await page.getByRole("button", { name: "Project settings" }).click();
  const settings = page.getByRole("dialog", { name: "Project settings" });
  await settings.getByRole("button", { name: /Manual Chat/ }).click();
  await expect
    .poll(async () => (await (await request.get(`/api/projects/${id}`)).json()).mode)
    .toBe("manual");
  await page.keyboard.press("Escape");

  const drawer = page.getByRole("region", { name: "Conversation" });
  await drawer.getByRole("button", { name: "Goal" }).click();
  await drawer
    .getByLabel("Message the team")
    .fill("Design a reinforcement learning framework for EV aggregators.");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByTestId("workflow-strip")).toContainText("Waiting for a relayed reply");
  const strip = drawer.getByTestId("manual-strip");
  await expect(strip).toContainText("1 prompt to relay by hand");
  await expect(page).toHaveTitle(/^\(1\) /);

  await strip.getByRole("button", { name: "Open" }).click();
  const sheet = page.getByRole("dialog", { name: "Manual Chat" });
  const req = sheet.getByTestId("manual-request");
  await expect(req).toHaveCount(1);
  await expect(req.getByRole("button", { name: "Copy prompt" })).toBeVisible();
  await req.getByText(/Show prompt/).click();
  await expect(req).toContainText("JSON schema for this reply (plan)");
  await req.getByLabel("Reply").fill(PLAN_REPLY);
  await req.getByRole("button", { name: "Import reply" }).click();

  // The imported plan creates the tasks; the first task is now waiting in the same sheet.
  await expect(sheet.getByTestId("manual-request")).toContainText(
    "JSON schema for this reply (execute_task)",
  );
  await expect(sheet.getByTestId("manual-request")).toContainText("Gemini");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("canvas").locator('[data-kind="task"]')).toHaveCount(2);

  await page.getByRole("button", { name: "Project settings" }).click();
  await settings
    .getByRole("navigation", { name: "Settings sections" })
    .getByRole("button", { name: "Tasks" })
    .click();
  await expect(settings.getByTestId("task-row")).toHaveCount(2);
});
