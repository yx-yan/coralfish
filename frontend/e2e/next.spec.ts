import { expect, test } from "@playwright/test";

// v2 foundation (docs/redesign-v2.md, step 3): the new screens live under /next beside the old ones.
test("v2: projects, studio sidebar, peek, theme and sheet", async ({ page }) => {
  await page.goto("/next");
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  const card = page.getByTestId("project-card").first();
  await expect(card).toContainText("Demo: EV Aggregator RL");
  await card.click();

  await expect(page).toHaveURL(/\/next\/p\/prj_/);
  const rows = page.getByTestId("agent-row");
  await expect(rows).toHaveCount(3);
  await rows.first().hover();
  await expect(page.getByRole("tooltip")).toContainText("Research Manager");

  const html = page.locator("html");
  const wasDark = (await html.getAttribute("class"))?.includes("dark") ?? false;
  await page.getByRole("button", { name: wasDark ? "Light theme" : "Dark theme" }).click();
  if (wasDark) await expect(html).not.toHaveClass(/dark/);
  else await expect(html).toHaveClass(/dark/);

  await page.goto("/next/kit");
  await page.getByRole("button", { name: "Open a sheet" }).click();
  const dialog = page.getByRole("dialog", { name: "Example sheet" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("img", { name: "Agent 4, needs you" })).toBeVisible();
});

test("the classic view links to the v2 preview", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "v2 preview" }).first().click();
  await expect(page).toHaveURL(/\/next\/p\/prj_/);
  await expect(page.getByTestId("agent-row").first()).toBeVisible();
});
