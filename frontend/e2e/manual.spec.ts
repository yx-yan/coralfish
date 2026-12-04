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

  await page.goto(`/p/${id}/settings`);
  await page.getByRole("button", { name: /Manual Chat/ }).click();
  await expect(page.getByTestId("mode-banner")).toContainText("Manual Chat mode");

  await page.getByRole("link", { name: "Group Chat" }).click();
  await page.getByTestId("demo-goal").click();
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByTestId("workflow-bar")).toContainText("Waiting for your manual reply");
  await expect(page.getByTestId("manual-count")).toHaveText("1");

  await page.getByRole("button", { name: "Open Manual inbox" }).click();
  const req = page.getByTestId("manual-request");
  await expect(req).toHaveCount(1);
  await req.getByText(/Show prompt/).click();
  await expect(req).toContainText("JSON schema for this reply (plan)");
  await req.getByLabel("Reply").fill(PLAN_REPLY);
  await req.getByRole("button", { name: "Import reply" }).click();

  // The imported plan creates the tasks; the first task is now waiting in the inbox.
  await expect(page.getByTestId("manual-request")).toContainText("JSON schema for this reply (execute_task)");
  await expect(page.getByTestId("manual-request")).toContainText("Gemini");
  await page.getByRole("link", { name: "Tasks" }).click();
  await expect(page.getByTestId("task-card")).toHaveCount(2);
});
