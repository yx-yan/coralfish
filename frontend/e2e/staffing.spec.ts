import { expect, test } from "@playwright/test";

// Step 9 of docs/redesign-v2.md (ADR 0010): the Manager proposes agents, the human adds one of two
// on the canvas, and keeps it.
test("approve one of two proposed agents, then keep it", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Staffing study" } })).json();
  const pid = project.id as string;
  await request.post(`/api/projects/${pid}/messages`, {
    data: { content: "Study EV aggregators; bring in new agents if useful.", mode: "goal" },
  });

  await page.goto(`/next/p/${pid}`);
  const proposed = page.getByTestId("proposed-agent");
  await expect(proposed).toHaveCount(2, { timeout: 20_000 });
  await expect(proposed.nth(0)).toContainText("Data Scout");
  await expect(proposed.nth(1)).toContainText("Critic");
  await proposed.filter({ hasText: "Critic" }).getByRole("checkbox").uncheck();
  await page.getByRole("button", { name: "Add 1" }).click();
  await expect(page.getByText("Added 1")).toBeVisible();

  const rows = page.getByTestId("agent-row");
  const scout = rows.filter({ hasText: "Data Scout" });
  await expect(scout).toBeVisible();
  await expect(scout).toHaveAttribute("data-temporary", "true");
  await expect(rows.filter({ hasText: "Critic" })).toHaveCount(0);

  const agents = (await (await request.get(`/api/projects/${pid}/agents`)).json()) as {
    handle: string;
    temporary: boolean;
  }[];
  expect(agents.find((a) => a.handle === "scout")?.temporary).toBe(true);

  await scout.hover();
  await page.getByRole("button", { name: "Edit Data Scout" }).click();
  const sheet = page.getByRole("dialog", { name: "Edit Data Scout" });
  await sheet.getByRole("button", { name: "Keep", exact: true }).click();
  await expect(sheet.getByRole("button", { name: "Keep", exact: true })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(scout).not.toHaveAttribute("data-temporary");
});
