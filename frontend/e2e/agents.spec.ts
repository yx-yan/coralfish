import { expect, test } from "@playwright/test";

// Step 8 of docs/redesign-v2.md: add an agent from the sheet, switch its model in place, archive it.
test("add an agent, switch its model, archive and restore it", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Agent team" } })).json();
  const pid = project.id as string;
  const agents = async () =>
    (await (await request.get(`/api/projects/${pid}/agents`)).json()) as {
      id: string;
      name: string;
      cli: string;
      cli_model: string | null;
      color: string;
    }[];

  await page.goto(`/next/p/${pid}`);
  await page.getByRole("button", { name: "New agent" }).click();
  const sheet = page.getByRole("dialog", { name: "New agent" });
  await sheet.getByLabel("Name").fill("Data Scout");
  await sheet.getByRole("radio", { name: "Claude Code" }).click();
  await sheet.getByRole("radio", { name: "Haiku" }).click();
  await sheet.getByRole("radio", { name: /^Colour 2/ }).click();
  await sheet.getByLabel("What it does").fill("Finds public datasets.");
  await sheet.getByRole("button", { name: "Add" }).click();
  await expect(sheet).toBeHidden();

  const row = page.getByTestId("agent-row").filter({ hasText: "Data Scout" });
  await expect(row).toBeVisible();
  const scout = (await agents()).find((a) => a.name === "Data Scout");
  expect(scout).toMatchObject({ cli: "claude_code", cli_model: "haiku", color: "tone-2" });

  // In place: the drawer header of the agent's thread.
  await row.click();
  const drawer = page.getByRole("region", { name: "Conversation" });
  await drawer.getByRole("button", { name: "Model for Data Scout" }).click();
  const switcher = drawer.getByRole("dialog", { name: "Model for Data Scout" });
  await expect(switcher.getByRole("radio", { name: "Haiku" })).toHaveAttribute("aria-checked", "true");
  await switcher.getByRole("radio", { name: "Opus" }).click();
  await expect(switcher.getByRole("radio", { name: "Opus" })).toHaveAttribute("aria-checked", "true");
  await switcher.getByRole("radio", { name: "Codex CLI" }).click();
  await expect(switcher.getByRole("radio", { name: "Default" })).toHaveAttribute("aria-checked", "true");
  await switcher.getByLabel("Other model id").fill("gpt-next-preview");
  await switcher.getByRole("button", { name: "Use" }).click();
  await expect
    .poll(async () => (await agents()).find((a) => a.name === "Data Scout"))
    .toMatchObject({ cli: "codex_cli", cli_model: "gpt-next-preview" });
  await page.keyboard.press("Escape");
  await expect(switcher).toBeHidden();

  // Talk to it once, so it has history and is archived rather than deleted.
  await drawer.getByLabel("Message Data Scout").fill("Which datasets?");
  await drawer.getByLabel("Message Data Scout").press("Enter");
  await expect(drawer.getByTestId("drawer-log").locator('[data-author="data-scout"]')).toHaveCount(1);

  await row.hover();
  await page.getByRole("button", { name: "Edit Data Scout" }).click();
  const edit = page.getByRole("dialog", { name: "Edit Data Scout" });
  await edit.getByRole("button", { name: "Archive", exact: true }).click();
  await edit.getByRole("button", { name: "Archive Data Scout" }).click();
  await expect(edit).toBeHidden();
  await expect(row).toHaveCount(0);

  await page.getByRole("button", { name: "New agent" }).click();
  const again = page.getByRole("dialog", { name: "New agent" });
  await again.getByRole("button", { name: "Restore" }).click();
  await expect(row).toBeVisible();
});
