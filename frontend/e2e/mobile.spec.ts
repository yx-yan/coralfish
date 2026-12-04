import { expect, test } from "@playwright/test";

test("mobile: chat, tasks and approvals are reachable", async ({ page, request }) => {
  const created = await (await request.post("/api/projects", { data: { name: "Mobile test" } })).json();
  await page.goto(`/p/${created.id}/chat`);
  await page.getByTestId("demo-goal").click();
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByTestId("workflow-bar")).toContainText("Waiting for approval");
  if (process.env.SCREENSHOTS) await page.screenshot({ path: "../docs/screenshots/mobile-chat.png" });
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("link", { name: "Approvals" }).click();
  await expect(
    page.getByTestId("approval-card").first().getByRole("button", { name: "Approve" }),
  ).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: "../docs/screenshots/mobile-approvals.png" });
});
