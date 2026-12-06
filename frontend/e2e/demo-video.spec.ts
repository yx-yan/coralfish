import { expect, test } from "@playwright/test";

// Records the README demo (docs/screenshots/demo.gif) from a real Mock-mode run. Skipped unless
// DEMO_VIDEO=1; run it with `npm run demo:video` (see scripts/demo-video.sh), which also slows the Mock
// provider down so each step is visible.
test.skip(!process.env.DEMO_VIDEO, "set DEMO_VIDEO=1 to record the README demo");
test.setTimeout(180_000);

test("README demo: goal, parallel agents, approval, report", async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    recordVideo: { dir: "test-results/demo-video", size: { width: 1440, height: 900 } },
  });
  const page = await context.newPage();
  const pause = (ms: number) => page.waitForTimeout(ms);

  await page.goto("/");
  await pause(1200);
  await page.getByTestId("project-card").filter({ hasText: "Demo: EV Aggregator RL" }).click();
  const drawer = page.getByRole("region", { name: "Conversation" });
  const canvas = page.getByTestId("canvas");
  await pause(1000);

  await drawer.getByRole("button", { name: "Goal" }).click();
  await drawer.getByTestId("demo-goal").click();
  await pause(1200);
  await drawer.getByRole("button", { name: "Send" }).click();

  // The manager plans and the specialists work until a gated file write waits for the human.
  await expect(drawer.getByTestId("workflow-strip")).toContainText("Waiting for you", { timeout: 60_000 });
  await page.getByTitle("Fit to screen").click();
  await pause(1500);

  const pending = canvas
    .locator('[data-kind="approval"]')
    .filter({ has: page.getByRole("button", { name: "Approve" }) });
  await pending.locator("button").first().click();
  const full = page.getByRole("dialog", { name: "Approval" }).getByTestId("approval-card");
  await expect(full).toContainText("Gated action");
  await pause(2500);
  await full.getByRole("button", { name: "Approve" }).click();
  await pause(800);
  await page.keyboard.press("Escape");

  // Review, proposal, then the research decision.
  await expect(pending).toHaveCount(1, { timeout: 60_000 });
  await drawer.getByRole("button", { name: /\d+ waiting/ }).click();
  await pause(800);
  await pending.locator("button").first().click();
  await expect(full).toContainText("Research decision");
  await pause(2000);
  await full.getByLabel("Decision note").pressSequentially("Approved. Keep the MPC baseline.", { delay: 25 });
  await full.getByRole("button", { name: "Approve" }).click();
  await pause(800);
  await page.keyboard.press("Escape");

  await expect(canvas.locator('[data-kind="goal"]').first()).toContainText("Done", { timeout: 60_000 });
  await page.getByTitle("Fit to screen").click();
  await pause(1500);

  // End on the report, opened from the project folder.
  await page.getByRole("button", { name: "Files", exact: true }).click();
  const files = page.getByRole("dialog", { name: "Files" });
  await files
    .getByRole("button", { name: /^report-/ })
    .first()
    .click();
  await pause(3000);

  await context.close(); // flushes the video
});
