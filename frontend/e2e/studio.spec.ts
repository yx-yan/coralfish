import { expect, test } from "@playwright/test";

// Step 5 of docs/redesign-v2.md: agent sidebar status levels and the conversation drawer.
test("talk to the team and to one agent; status follows a workflow", async ({ page, request }) => {
  const [project] = await (await request.get("/api/projects")).json();
  await page.goto(`/next/p/${project.id}`);
  const drawer = page.getByRole("region", { name: "Conversation" });
  const log = drawer.getByTestId("drawer-log");
  await expect(drawer.getByText("Team", { exact: true })).toBeVisible();

  await drawer.getByLabel("Message the team").fill("Hello team");
  await drawer.getByLabel("Message the team").press("Enter");
  await expect(log.locator('[data-author="you"]').last()).toHaveText("Hello team");
  await expect(log.locator('[data-author="manager"]').last()).not.toBeEmpty();

  const engineer = page.getByTestId("agent-row").filter({ hasText: "Engineer" });
  await engineer.click();
  await expect(engineer).toHaveAttribute("aria-pressed", "true");
  await drawer.getByLabel("Message Engineer & Reviewer").fill("Why no battery wear in the reward?");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(drawer.getByLabel("Message Engineer & Reviewer")).toHaveValue("");
  await expect(log.locator('[data-author="engineer"]')).toHaveCount(1);
  await expect(log).toContainText("Why no battery wear");

  await drawer.getByRole("button", { name: "Back to team" }).click();
  await expect(log).not.toContainText("Why no battery wear");
  await expect(log).toContainText("Hello team");

  await drawer.getByRole("button", { name: "Goal" }).click();
  await drawer
    .getByLabel("Message the team")
    .fill("Design a reinforcement learning framework for coordinating EV aggregators.");
  await drawer.getByRole("button", { name: "Send" }).click();
  // The demo stops at gated file writes (parallel tasks may reach one each): agents need the human.
  const waiting = page.locator('[data-testid="agent-row"][data-status="needs"]');
  await expect(waiting.first()).toBeVisible({ timeout: 20_000 });
  await waiting.first().hover();
  await expect(page.getByRole("tooltip")).toContainText("Step");
  await expect(drawer.getByRole("button", { name: /\d+ waiting/ })).toBeVisible();
});
