import { expect, test } from "@playwright/test";
import { basename, resolve } from "node:path";

// Attach this repository itself (read-only) and browse it.
const REPO = resolve(process.cwd(), "..");

test("attach a repository and browse it read-only", async ({ page, request }) => {
  const [project] = await (await request.get("/api/projects")).json();
  const pid = project.id as string;
  try {
    await page.goto(`/p/${pid}`);
    await page.getByRole("button", { name: "Project settings" }).click();
    const settings = page.getByRole("dialog", { name: "Project settings" });
    await settings
      .getByRole("navigation", { name: "Settings sections" })
      .getByRole("button", { name: "Repository" })
      .click();
    await settings.getByLabel("Repository path").fill(REPO);
    await settings.getByRole("button", { name: "Attach repository" }).click();
    await expect(settings.getByRole("button", { name: "Detach" })).toBeVisible();
    await page.keyboard.press("Escape");

    await page.getByRole("button", { name: "Files", exact: true }).click();
    const sheet = page.getByRole("dialog", { name: "Files" });
    await sheet.getByRole("tab", { name: "Repository" }).click();
    const files = sheet.getByRole("list", { name: "Repository files" });
    await files.getByRole("button", { name: /^backend\/$/ }).click();
    await expect(files.getByRole("button", { name: /^app\/$/ })).toBeVisible();
    await sheet
      .getByRole("navigation", { name: "Repository path" })
      .getByRole("button", { name: basename(REPO), exact: true })
      .click();
    await files.getByRole("button", { name: /README\.md/ }).click();
    await expect(sheet.getByRole("heading", { name: /Coralfish/ }).first()).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`/p/${pid}\\?file=$`)); // the sheet is in the URL, browsing is not
    await page.keyboard.press("Escape");

    // Code & runs lists branches and runs; none exist yet.
    await page.getByRole("button", { name: "Code & runs" }).click();
    const code = page.getByRole("dialog", { name: "Code & runs" });
    await expect(code.getByText("No coding task has run yet.")).toBeVisible();
    await expect(code.getByText("No runs yet.")).toBeVisible();

    // Hidden paths stay hidden through the API as well.
    const env = await request.get(`/api/projects/${pid}/repo/content?path=.git/config`);
    expect(env.status()).toBe(403);
  } finally {
    await request.patch(`/api/projects/${pid}`, { data: { repo_path: "" } });
  }
});
