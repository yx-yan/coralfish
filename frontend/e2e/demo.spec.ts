import { expect, test, type Page } from "@playwright/test";

// Saves product screenshots for the README when SCREENSHOTS=1. Every image comes from this real run.
const shoot = async (page: Page, name: string) => {
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `../docs/screenshots/${name}.png` });
};

test("demo goal: plan, delegate, gate, approve, resume, report", async ({ page, request }) => {
  await page.goto("/");
  await expect(page.getByTestId("mode-banner")).toContainText("Mock mode");
  await expect(page.getByTestId("mode-banner")).toContainText("Connected");

  await page.getByTestId("demo-goal").click();
  await page.getByRole("button", { name: "Send" }).click();

  // The manager plans, the specialists work, and the workflow pauses on a gated file write.
  await expect(page.getByTestId("workflow-bar")).toContainText("Waiting for approval");
  await expect(page.locator('[data-kind="plan"]')).toHaveCount(1);
  await expect(page.locator('[data-kind="task_output"]').first()).toBeVisible();
  await expect(page.getByText("Simulated").first()).toBeVisible();
  await expect(page.getByTestId("pending-count")).toHaveText("1");
  await expect(page).toHaveTitle(/^\(1\) /); // the waiting approval shows in the tab title
  await shoot(page, "chat");

  await page.getByRole("link", { name: "Tasks" }).click();
  await expect(page.getByTestId("column-waiting_approval").getByTestId("task-card")).toHaveCount(1);
  await expect(page.getByTestId("column-completed").getByTestId("task-card")).toHaveCount(1);
  await shoot(page, "tasks");

  await page.getByRole("link", { name: "Approvals" }).click();
  const card = page.getByTestId("approval-card").first();
  await expect(card).toContainText("documents/problem_formulation.md");
  await expect(card).toContainText("Gated action");
  await shoot(page, "approval-tool");
  await card.getByRole("button", { name: "Approve" }).click();

  // After approval the workflow resumes, finishes the tasks, reviews, and asks for the research decision.
  const decision = page.getByTestId("approval-card").filter({ hasText: "Research decision" });
  await expect(decision).toBeVisible();
  await shoot(page, "approval-decision");
  await decision.getByLabel("Decision note").fill("Approved. Keep the MPC baseline.");
  await decision.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Nothing is waiting for your decision.")).toBeVisible();

  await page.getByRole("link", { name: "Group Chat" }).click();
  await expect(page.getByTestId("workflow-bar")).toContainText("Completed");
  await expect(page.locator('[data-kind="report"]')).toBeVisible();
  await shoot(page, "report");

  // The whole workflow as one Markdown file: from the bar, and saved into Files from the dashboard.
  const href = await page
    .getByTestId("workflow-bar")
    .getByRole("link", { name: "Export" })
    .getAttribute("href");
  const md = await (await request.get(href!)).text();
  expect(md).toContain("## Plan");
  expect(md).toContain("**Human decision: approved**");

  await page.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByTestId("stat-tokens")).toContainText("unavailable");
  await shoot(page, "dashboard");
  await page.getByRole("button", { name: "save to Files" }).first().click();
  await expect(page.getByRole("link", { name: /saved to exports\/researchos-/ })).toBeVisible();

  await page.getByRole("link", { name: "Files" }).click();
  await page.getByRole("button", { name: /problem_formulation\.md/ }).click();
  await expect(page.locator(".katex").first()).toBeVisible();
  await shoot(page, "files");

  await page.getByRole("link", { name: "Memory" }).click();
  await expect(
    page.getByTestId("memory-item").filter({ hasText: "Confirmed by human" }).first(),
  ).toBeVisible();
  await shoot(page, "memory");
});

test("rejecting a gated action does not write the file", async ({ page, request }) => {
  const projects = await (await request.get("/api/projects")).json();
  const created = await (await request.post("/api/projects", { data: { name: "Reject test" } })).json();
  expect(projects.length).toBeGreaterThan(0);
  await page.goto(`/p/${created.id}/chat`);
  await page.getByTestId("demo-goal").click();
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByTestId("workflow-bar")).toContainText("Waiting for approval");
  await page.getByRole("link", { name: "Approvals" }).click();
  await page.getByTestId("approval-card").first().getByRole("button", { name: "Reject" }).click();
  await expect(page.getByTestId("approval-card").filter({ hasText: "Research decision" })).toBeVisible();
  const files = await (await request.get(`/api/projects/${created.id}/files`)).json();
  expect(files.map((f: { path: string }) => f.path)).not.toContain("documents/problem_formulation.md");
});
