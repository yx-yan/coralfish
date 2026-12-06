import { expect, test, type Page } from "@playwright/test";

// The demo workflow on the v2 screens (docs/redesign-v2.md step 10c), with the coverage of the classic
// demo test. Saves product screenshots for the README when SCREENSHOTS=1; every image comes from this run.
const shoot = async (page: Page, name: string) => {
  if (process.env.SCREENSHOTS)
    await page.screenshot({ path: `../docs/screenshots/${name}.png`, animations: "disabled" });
};
const GOAL = "Design a reinforcement learning framework for EV aggregators.";

test("demo goal: plan, delegate, gate, approve, resume, report", async ({ page, request }) => {
  await page.goto("/");
  const card = page.getByTestId("project-card").filter({ hasText: "Demo: EV Aggregator RL" });
  await card.click();
  const pid = page.url().split("/p/")[1];
  const drawer = page.getByRole("region", { name: "Conversation" });
  const canvas = page.getByTestId("canvas");

  await drawer.getByRole("button", { name: "Goal" }).click();
  await drawer.getByTestId("demo-goal").click(); // Mock mode offers the demo goal
  await expect(drawer.getByLabel("Message the team")).toHaveValue(/electric vehicle aggregators/);
  await drawer.getByRole("button", { name: "Send" }).click();

  // The manager plans, the specialists work, and the workflow pauses on a gated file write.
  const strip = drawer.getByTestId("workflow-strip");
  await expect(strip).toContainText("Waiting for you", { timeout: 20_000 });
  await expect(drawer.getByTestId("drawer-log")).toContainText("Simulated output");
  await expect(canvas.locator('[data-kind="task"]').first()).toBeVisible();
  await expect(page).toHaveTitle(/^\(1\) /); // the waiting approval shows in the tab title
  await shoot(page, "chat");

  // One task is done and one waits for the approval (they run in parallel).
  await expect(canvas.locator('[data-kind="task"]').filter({ hasText: "Done" })).toHaveCount(1);
  // Project settings → Tasks shows the same.
  await page.getByRole("button", { name: "Project settings" }).click();
  const settings = page.getByRole("dialog", { name: "Project settings" });
  const tabs = settings.getByRole("navigation", { name: "Settings sections" });
  await tabs.getByRole("button", { name: "Tasks" }).click();
  await expect(
    settings.getByRole("region", { name: "Waiting for Approval" }).getByTestId("task-row"),
  ).toHaveCount(1);
  await expect(settings.getByRole("region", { name: "Completed" }).getByTestId("task-row")).toHaveCount(1);
  await shoot(page, "tasks");
  await page.keyboard.press("Escape");

  // The approval card opens the whole request.
  const pendingApproval = canvas
    .locator('[data-kind="approval"]')
    .filter({ has: page.getByRole("button", { name: "Approve" }) });
  await expect(pendingApproval).toHaveCount(1);
  await pendingApproval.locator("button").first().click();
  const sheet = page.getByRole("dialog", { name: "Approval" });
  const full = sheet.getByTestId("approval-card");
  await expect(full).toContainText("documents/problem_formulation.md");
  await expect(full).toContainText("Gated action");
  await shoot(page, "approval-tool");
  await full.getByRole("button", { name: "Approve" }).click();
  await expect(full.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await page.keyboard.press("Escape");

  // After approval the workflow resumes, finishes the tasks, reviews, and asks for the research decision.
  await expect(pendingApproval).toHaveCount(1, { timeout: 20_000 });
  await drawer.getByRole("button", { name: /\d+ waiting/ }).click(); // brings the card into view
  await expect(pendingApproval).toBeInViewport();
  await pendingApproval.locator("button").first().click();
  await expect(full).toContainText("Research decision");
  await shoot(page, "approval-decision");
  await full.getByLabel("Decision note").fill("Approved. Keep the MPC baseline.");
  await full.getByRole("button", { name: "Approve" }).click();
  await expect(full).toContainText("Approved. Keep the MPC baseline.");
  await page.keyboard.press("Escape");
  await expect(pendingApproval).toHaveCount(0);

  const goal = canvas.locator('[data-kind="goal"]').first();
  await expect(goal).toContainText("Done", { timeout: 20_000 });
  await expect(strip).toBeHidden();
  await expect(
    canvas
      .locator('[data-kind="file"]')
      .filter({ hasText: /report/i })
      .first(),
  ).toBeVisible();
  await page.getByTitle("Fit to screen").click();
  await shoot(page, "report");

  // The whole workflow as one Markdown file: from the goal card, and saved into Files from Usage.
  const href = await goal.getByRole("link", { name: "Export" }).getAttribute("href");
  const md = await (await request.get(href!)).text();
  expect(md).toContain("## Plan");
  expect(md).toContain("**Human decision: approved**");

  await page.getByRole("button", { name: "Project settings" }).click();
  await tabs.getByRole("button", { name: "Usage & workflows" }).click();
  await expect(settings.getByTestId("stat-tokens")).toContainText("unavailable");
  await shoot(page, "dashboard");
  await settings.getByRole("button", { name: "save to Files" }).first().click();
  await expect(settings.getByRole("link", { name: /saved to exports\/coralfish-/ })).toBeVisible();

  await tabs.getByRole("button", { name: "Memory" }).click();
  await expect(
    settings.getByTestId("memory-item").filter({ hasText: "Confirmed by human" }).first(),
  ).toBeVisible();
  await shoot(page, "memory");
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Files", exact: true }).click();
  const files = page.getByRole("dialog", { name: "Files" });
  await files.getByRole("button", { name: /problem_formulation\.md/ }).click();
  await expect(files.locator(".katex").first()).toBeVisible();
  await shoot(page, "files");
  expect(pid).toMatch(/^prj_/);
});

test("rejecting a gated action does not write the file", async ({ page, request }) => {
  const created = await (await request.post("/api/projects", { data: { name: "Reject test" } })).json();
  await request.post(`/api/projects/${created.id}/messages`, { data: { content: GOAL, mode: "goal" } });
  await page.goto(`/p/${created.id}`);
  const canvas = page.getByTestId("canvas");
  const approval = canvas.locator('[data-kind="approval"]').first();
  await expect(approval.getByRole("button", { name: "Reject" })).toBeVisible({ timeout: 20_000 });
  await approval.getByRole("button", { name: "Reject" }).click();
  await expect(approval).toContainText("Rejected");

  // The workflow still reaches the research decision, without the file.
  const decision = canvas
    .locator('[data-kind="approval"]')
    .filter({ has: page.getByRole("button", { name: "Approve" }) });
  await expect(decision).toHaveCount(1, { timeout: 20_000 });
  await page.getByRole("button", { name: /\d+ waiting/ }).click();
  await decision.locator("button").first().click();
  await expect(page.getByRole("dialog", { name: "Approval" })).toContainText("Research decision");
  const files = await (await request.get(`/api/projects/${created.id}/files`)).json();
  expect(files.map((f: { path: string }) => f.path)).not.toContain("documents/problem_formulation.md");
});
