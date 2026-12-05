import { expect, test } from "@playwright/test";
import { basename, resolve } from "node:path";

// Attach this repository itself (read-only) and browse it.
const REPO = resolve(process.cwd(), "..");

test("attach a repository and browse it read-only", async ({ page, request }) => {
  const [project] = await (await request.get("/api/projects")).json();
  const pid = project.id as string;
  try {
    await page.goto(`/p/${pid}/settings`);
    await page.getByLabel("Repository path").fill(REPO);
    await page.getByRole("button", { name: "Attach repository" }).click();
    await expect(page.getByRole("button", { name: "Detach" })).toBeVisible();

    await page.goto(`/p/${pid}/files`);
    await page.getByRole("tab", { name: "Repository" }).click();
    const files = page.getByRole("list", { name: "Repository files" });
    await files.getByRole("button", { name: /^backend\/$/ }).click();
    await expect(files.getByRole("button", { name: /^app\/$/ })).toBeVisible();
    await page
      .getByRole("navigation", { name: "Repository path" })
      .getByRole("button", { name: basename(REPO), exact: true })
      .click();
    await files.getByRole("button", { name: /README\.md/ }).click();
    await expect(page.getByRole("heading", { name: /ResearchOS/ }).first()).toBeVisible();

    // The Code page lists branches and runs; none exist yet.
    await page.goto(`/p/${pid}/code`);
    await expect(page.getByRole("heading", { name: "Code & runs" })).toBeVisible();
    await expect(page.getByText("No coding task has run yet.")).toBeVisible();
    await expect(page.getByText("No runs yet.")).toBeVisible();

    // Hidden paths stay hidden through the API as well.
    const env = await request.get(`/api/projects/${pid}/repo/content?path=.git/config`);
    expect(env.status()).toBe(403);
  } finally {
    await request.patch(`/api/projects/${pid}`, { data: { repo_path: "" } });
  }
});
