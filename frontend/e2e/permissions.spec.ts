import { expect, test } from "@playwright/test";

test("the human sets the permission ceiling; network stays locked off", async ({ page, request }) => {
  const [project] = await (await request.get("/api/projects")).json();
  const pid = project.id as string;
  try {
    await page.goto(`/p/${pid}/settings`);
    await expect(page.getByLabel("network level")).toBeDisabled();
    await expect(page.getByLabel("experiment.run level")).toBeEnabled(); // usable since ADR 0008 step 4
    await expect(page.getByLabel("repo.write level")).toBeEnabled();
    await page.getByLabel("repo.read level").selectOption("ask");
    await page.getByLabel("repo.read scope").fill("src/**\nreports/**");
    await page.getByRole("button", { name: "Save permissions" }).click();
    await expect
      .poll(async () => (await (await request.get(`/api/projects/${pid}`)).json()).permissions["repo.read"])
      .toEqual({ level: "ask", scope: ["src/**", "reports/**"] });
    await page.reload();
    await expect(page.getByLabel("repo.read level")).toHaveValue("ask");
  } finally {
    await request.patch(`/api/projects/${pid}`, {
      data: { permissions: { "repo.read": { level: "delegate", scope: ["**"] } } },
    });
  }
});
