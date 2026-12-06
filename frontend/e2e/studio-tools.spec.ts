import { expect, test } from "@playwright/test";

// Step 10b-1 of docs/redesign-v2.md: the task list and the file viewer in the studio (Manual Chat: manual.spec).
const GOAL = "Design a reinforcement learning framework for EV aggregators.";

test("files: upload from the sidebar, open a file card, tasks in settings", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Tools study" } })).json();
  const pid = project.id as string;
  await page.goto(`/p/${pid}`);

  // Upload into the workspace from the Files sheet; the URL of the studio stays the same.
  await page.getByRole("button", { name: "Files", exact: true }).click();
  const files = page.getByRole("dialog", { name: "Files" });
  await files.getByLabel("File to upload").setInputFiles({
    name: "notes.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Field notes\n\nCharging peaks at 19:00."),
  });
  await expect(files).toContainText("Charging peaks at 19:00.");
  await expect(page).toHaveURL(new RegExp(`/p/${pid}\\?file=$`)); // the sheet is in the URL, browsing is not

  // A PDF previews as the text agents read, with page markers.
  await files.getByLabel("File to upload").setInputFiles("e2e/fixtures/paper.pdf");
  await expect(files.getByTestId("pdf-note")).toBeVisible();
  await expect(files).toContainText("--- page 2 ---");
  await expect(files).toContainText("Results: lower charging cost than MPC");
  await page.keyboard.press("Escape");
  await expect(files).toBeHidden();

  // Point the team to the file in a message.
  const drawer = page.getByRole("region", { name: "Conversation" });
  await drawer.getByRole("button", { name: "Reference a workspace file" }).click();
  await drawer.getByRole("button", { name: "context/notes.md" }).click();
  await page.keyboard.press("Escape");
  await drawer.getByLabel("Message the team").fill("Please read my field notes.");
  await drawer.getByRole("button", { name: "Send" }).click();
  await expect(
    drawer.getByTestId("drawer-message").filter({ hasText: "Please read my field notes." }),
  ).toContainText("context/notes.md");

  // A workflow writes a file; its card opens the sheet at that file.
  await drawer.getByRole("button", { name: "Goal" }).click();
  await drawer.getByLabel("Message the team").fill(GOAL);
  await drawer.getByRole("button", { name: "Send" }).click();
  const canvas = page.getByTestId("canvas");
  const approval = canvas.locator('[data-kind="approval"]').first();
  await expect(approval).toBeVisible({ timeout: 20_000 });
  await approval.getByRole("button", { name: "Approve" }).click();
  const fileCard = canvas.locator('[data-kind="file"]').first();
  await expect(fileCard).toBeVisible({ timeout: 20_000 });
  await fileCard.getByRole("button", { name: "Open" }).click();
  await expect(files).toBeVisible();
  await expect(files.getByRole("button", { name: "Delete" })).toBeVisible();
  await page.keyboard.press("Escape");

  // Project settings → Tasks: one row per task; a row opens the task detail in place.
  await page.getByRole("button", { name: "Project settings" }).click();
  const sheet = page.getByRole("dialog", { name: "Project settings" });
  await sheet
    .getByRole("navigation", { name: "Settings sections" })
    .getByRole("button", { name: "Tasks" })
    .click();
  const rows = sheet.getByTestId("task-row");
  await expect(rows.first()).toBeVisible();
  await rows.first().click();
  await expect(sheet.getByRole("region", { name: /^Task T\d+/ })).toContainText("Acceptance criteria");
  await sheet.getByRole("button", { name: "← All tasks" }).click();
  await expect(rows.first()).toBeVisible();
});
