import { expect, test } from "@playwright/test";

// Step 7 of docs/redesign-v2.md: an agent's work log.
test("open an agent's work, decide in the log, expand what it wrote", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Focus study" } })).json();
  const pid = project.id as string;
  await request.post(`/api/projects/${pid}/messages`, {
    data: { content: "Design a reinforcement learning framework for EV aggregators.", mode: "goal" },
  });

  await page.goto(`/next/p/${pid}`);
  const waiting = page.locator('[data-testid="agent-row"][data-status="needs"]').first();
  await expect(waiting).toBeVisible({ timeout: 20_000 });
  await waiting.click();
  await page.getByRole("link", { name: "Open work →" }).click();
  await expect(page).toHaveURL(/\/next\/p\/prj_\w+\/a\/agt_/);

  const steps = page.getByTestId("work-step");
  const ask = steps.filter({ hasText: "Asked to write" }).first();
  await expect(ask).toHaveAttribute("data-status", "needs");
  await ask.getByRole("button", { name: "Approve" }).click();
  await expect(steps.filter({ hasText: "Asked to write" })).toHaveCount(0, { timeout: 20_000 });

  const wrote = steps.filter({ hasText: /^.*Wrote documents\// }).first();
  await expect(wrote).toBeVisible();
  await wrote.getByRole("button").first().click();
  await expect(wrote.locator("pre")).toBeVisible();

  await page
    .getByRole("navigation", { name: "Agents" })
    .getByRole("link", { name: /Research Manager/ })
    .click();
  await expect(steps.first()).toContainText("Planned the work");
  await steps.first().getByRole("button").first().click();
  await expect(steps.first()).toContainText("Plan");

  const drawer = page.getByRole("region", { name: "Conversation" });
  await drawer.getByLabel("Message Research Manager").fill("Which task is riskiest?");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByTestId("drawer-log").locator('[data-author="manager"]')).toHaveCount(1);
});
