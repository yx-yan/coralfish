import { expect, test } from "@playwright/test";

// Step 10a of docs/redesign-v2.md: Project settings sheet and workflow controls in the studio.
test("project settings: rename, limits, memory, usage, activity", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Settings study" } })).json();
  const pid = project.id as string;
  await page.goto(`/next/p/${pid}`);

  await page.getByRole("button", { name: "Project settings" }).click();
  const sheet = page.getByRole("dialog", { name: "Project settings" });
  const tabs = sheet.getByRole("navigation", { name: "Settings sections" });

  await sheet.getByLabel("Project name").fill("Settings study 2");
  await sheet.getByRole("button", { name: "Rename" }).click();
  await expect(page.getByRole("complementary", { name: "Agents" })).toContainText("Settings study 2");

  await tabs.getByRole("button", { name: "Limits" }).click();
  await sheet.getByLabel("Team size limit (agents the Manager may add count)").fill("4");
  await sheet.getByRole("button", { name: "Save limits" }).click();
  await expect
    .poll(async () => (await (await request.get(`/api/projects/${pid}`)).json()).limits.team_max)
    .toBe(4);

  await tabs.getByRole("button", { name: "Memory" }).click();
  await sheet.getByRole("button", { name: "Add memory" }).click();
  await sheet.getByLabel("Title").fill("Use SI units");
  await sheet.getByLabel("Content").fill("All quantities in SI units.");
  await sheet.getByRole("button", { name: "Save" }).click();
  await expect(sheet).toContainText("Use SI units");

  await tabs.getByRole("button", { name: "Usage & workflows" }).click();
  await expect(sheet).toContainText("Model calls");

  await tabs.getByRole("button", { name: "Activity" }).click();
  await expect(sheet.getByRole("table")).toContainText("project.created");

  await tabs.getByRole("button", { name: "Engines" }).click();
  await expect(sheet).toContainText("Claude Code");
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
});

test("stop a workflow from the drawer; the goal card follows", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Controls study" } })).json();
  const pid = project.id as string;
  await request.post(`/api/projects/${pid}/messages`, {
    data: { content: "Design a reinforcement learning framework for EV aggregators.", mode: "goal" },
  });
  await page.goto(`/next/p/${pid}`);
  const strip = page.getByTestId("workflow-strip");
  await expect(strip).toContainText("Waiting for you", { timeout: 20_000 });
  await expect(strip.getByRole("link", { name: "Export" })).toHaveAttribute("href", /\/export$/);
  await strip.getByRole("button", { name: "Stop" }).click();
  await strip.getByRole("button", { name: "Stop workflow" }).click();
  await expect(strip).toBeHidden();
  const goal = page.getByTestId("canvas").locator('[data-kind="goal"]').first();
  await expect(goal).toContainText("Stopped");
  await expect(goal.getByRole("button", { name: "Stop" })).toHaveCount(0);
});
