import { expect, test, type Page } from "@playwright/test";

const openPermissions = async (page: Page) => {
  await page.getByRole("button", { name: "Project settings" }).click();
  const sheet = page.getByRole("dialog", { name: "Project settings" });
  await sheet
    .getByRole("navigation", { name: "Settings sections" })
    .getByRole("button", { name: "Permissions" })
    .click();
  return sheet;
};

test("the human sets the permission ceiling; network stays locked off", async ({ page, request }) => {
  const [project] = await (await request.get("/api/projects")).json();
  const pid = project.id as string;
  try {
    await page.goto(`/next/p/${pid}`);
    let sheet = await openPermissions(page);
    await expect(sheet.getByLabel("network level")).toBeDisabled();
    await expect(sheet.getByLabel("experiment.run level")).toBeEnabled(); // usable since ADR 0008 step 4
    await expect(sheet.getByLabel("repo.write level")).toBeEnabled();
    await sheet.getByLabel("repo.read level").selectOption("ask");
    await sheet.getByLabel("repo.read scope").fill("src/**\nreports/**");
    await sheet.getByRole("button", { name: "Save permissions" }).click();
    await expect
      .poll(async () => (await (await request.get(`/api/projects/${pid}`)).json()).permissions["repo.read"])
      .toEqual({ level: "ask", scope: ["src/**", "reports/**"] });
    await page.reload();
    sheet = await openPermissions(page);
    await expect(sheet.getByLabel("repo.read level")).toHaveValue("ask");
  } finally {
    await request.patch(`/api/projects/${pid}`, {
      data: { permissions: { "repo.read": { level: "delegate", scope: ["**"] } } },
    });
  }
});
