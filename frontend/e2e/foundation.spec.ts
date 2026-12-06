import { expect, test } from "@playwright/test";

// Foundation: projects home, studio sidebar, peek, theme, sheet, and file deep links.
test("projects, studio sidebar, peek, theme and sheet", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();

  await page.getByRole("button", { name: "New project" }).click();
  const dialog = page.getByRole("dialog", { name: "New project" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  const card = page.getByTestId("project-card").first();
  await expect(card).toContainText("Demo: EV Aggregator RL");
  await card.click();

  await expect(page).toHaveURL(/\/p\/prj_/);
  const rows = page.getByTestId("agent-row");
  await expect(rows).toHaveCount(3);
  await rows.first().hover();
  await expect(page.getByRole("tooltip")).toContainText("Research Manager");

  const html = page.locator("html");
  const wasDark = (await html.getAttribute("class"))?.includes("dark") ?? false;
  await page.getByRole("button", { name: wasDark ? "Light theme" : "Dark theme" }).click();
  if (wasDark) await expect(html).not.toHaveClass(/dark/);
  else await expect(html).toHaveClass(/dark/);
});

test("deep link opens the Files sheet", async ({ page, request }) => {
  const [project] = await (await request.get("/api/projects")).json();
  const pid = project.id as string;

  await page.goto(`/p/${pid}?file=context%2FREADME.md`);
  await expect(page.getByRole("dialog", { name: "Files" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(new RegExp(`/p/${pid}$`));
});
