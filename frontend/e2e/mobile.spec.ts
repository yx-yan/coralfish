import { expect, test } from "@playwright/test";

// Step 10c of docs/redesign-v2.md: on a phone the sidebar is a strip of agent marks, the canvas a card
// list and the drawer a bottom sheet.
test("mobile: give a goal, approve on a card, talk to one agent", async ({ page, request }) => {
  const created = await (await request.post("/api/projects", { data: { name: "Mobile test" } })).json();
  await page.goto(`/p/${created.id}`);
  const strip = page.getByRole("complementary", { name: "Agents" });
  await expect(strip.getByTestId("agent-row")).toHaveCount(3);
  const canvas = page.getByTestId("canvas");
  await expect(canvas).toContainText("Give the team a goal");

  await page.getByRole("button", { name: /Message the team/ }).click();
  const talk = page.getByRole("dialog", { name: "Conversation" });
  await talk.getByRole("button", { name: "Goal" }).click();
  await talk
    .getByLabel("Message the team")
    .fill("Design a reinforcement learning framework for EV aggregators.");
  await talk.getByRole("button", { name: "Send" }).click();
  await expect(talk.getByTestId("workflow-strip")).toContainText("Waiting for you", { timeout: 20_000 });
  if (process.env.SCREENSHOTS)
    await page.screenshot({ path: "../docs/screenshots/mobile-chat.png", animations: "disabled" });

  // "N waiting" closes the sheet and scrolls to the approval in the card list.
  await talk.getByRole("button", { name: /\d+ waiting/ }).click();
  await expect(talk).toBeHidden();
  const approval = canvas.locator('[data-kind="approval"]').first();
  await expect(approval).toBeInViewport();
  if (process.env.SCREENSHOTS)
    await page.screenshot({ path: "../docs/screenshots/mobile-approvals.png", animations: "disabled" });
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(approval).toContainText("Approved");
  await expect(canvas.locator('[data-kind="file"]').first()).toBeVisible({ timeout: 20_000 });

  // A mark in the strip opens that agent's thread.
  await strip.getByTestId("agent-row").nth(1).click();
  await expect(talk.getByRole("button", { name: "Back to team" })).toBeVisible();
  await talk.getByRole("button", { name: "Close conversation" }).click();
  await expect(talk).toBeHidden();

  // The other sheets open from the strip too.
  await strip.getByRole("button", { name: "Project settings" }).click();
  await expect(page.getByRole("dialog", { name: "Project settings" })).toBeVisible();
});
