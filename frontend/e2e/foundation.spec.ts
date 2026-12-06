import { expect, test } from "@playwright/test";

// Foundation (docs/redesign-v2.md steps 3 and 10d): projects home, studio sidebar, peek, theme, sheet,
// and the old addresses that now redirect.
test("projects, studio sidebar, peek, theme and sheet", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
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

  await page.goto("/kit");
  await page.getByRole("button", { name: "Open a sheet" }).click();
  const dialog = page.getByRole("dialog", { name: "Example sheet" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("img", { name: "Agent 4, needs you" })).toBeVisible();
});

test("old addresses redirect: /next and the classic pages", async ({ page, request }) => {
  const [project] = await (await request.get("/api/projects")).json();
  const pid = project.id as string;

  await page.goto(`/next/p/${pid}`);
  await expect(page).toHaveURL(new RegExp(`/p/${pid}$`));
  await page.goto("/next");
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();

  await page.goto(`/p/${pid}/chat`);
  await expect(page).toHaveURL(new RegExp(`/p/${pid}$`));
  await expect(page.getByRole("complementary", { name: "Agents" })).toBeVisible();

  // A classic file link opens the Files sheet.
  await page.goto(`/p/${pid}/files?path=context%2Fproject_context.md`);
  await expect(page).toHaveURL(new RegExp(`/p/${pid}\\?file=context%2Fproject_context\\.md$`));
  await expect(page.getByRole("dialog", { name: "Files" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(new RegExp(`/p/${pid}$`));
});
