import { expect, type Page, test } from "@playwright/test";

// Step 6 of docs/redesign-v2.md: the canvas.
async function canvasOf(page: Page, pid: string) {
  return (await (await page.request.get(`/api/projects/${pid}/canvas`)).json()) as {
    canvas: {
      cards: Record<string, { x: number; y: number; ref?: string; kind: string; board: string }>;
      hidden: string[];
    };
  };
}

test("work lands on the canvas; approve, move, remove and group cards", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Canvas study" } })).json();
  const pid = project.id as string;
  await page.goto(`/next/p/${pid}`);
  const canvas = page.getByTestId("canvas");
  await expect(canvas).toContainText("Give the team a goal");

  const drawer = page.getByRole("region", { name: "Conversation" });
  await drawer.getByRole("button", { name: "Goal" }).click();
  await drawer
    .getByLabel("Message the team")
    .fill("Design a reinforcement learning framework for EV aggregators.");
  await drawer.getByRole("button", { name: "Send" }).click();

  const cards = canvas.getByTestId("canvas-card");
  await expect(cards.filter({ has: page.locator("text=Goal") }).first()).toBeVisible({ timeout: 20_000 });
  await expect(canvas.locator('[data-kind="task"]').first()).toBeVisible();
  const approval = canvas.locator('[data-kind="approval"]').first();
  await expect(approval).toBeVisible({ timeout: 20_000 });

  // The waiting agent's cursor sits on the approval; the drawer brings it into view.
  await expect(canvas.getByTestId("agent-cursor").first()).toBeVisible();
  await drawer.getByRole("button", { name: /\d+ waiting/ }).click();
  await expect(approval).toBeInViewport();

  // Approve on the card: the workflow continues and writes a file.
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(approval).toContainText("Approved");
  await expect(canvas.locator('[data-kind="file"]').first()).toBeVisible({ timeout: 20_000 });

  // Drag the goal card; the move is saved.
  const goal = canvas.locator('[data-kind="goal"]').first();
  const goalRef = (await goal.getAttribute("data-ref"))!;
  const before = Object.values((await canvasOf(page, pid)).canvas.cards).find((c) => c.ref === goalRef)!;
  const box = (await goal.boundingBox())!;
  await page.mouse.move(box.x + 30, box.y + 20);
  await page.mouse.down();
  await page.mouse.move(box.x + 130, box.y + 120, { steps: 8 });
  await page.mouse.up();
  await expect
    .poll(
      async () => Object.values((await canvasOf(page, pid)).canvas.cards).find((c) => c.ref === goalRef)!.x,
    )
    .toBeGreaterThan(before.x + 40);

  // Remove a task card; it stays removed after a reload.
  const task = canvas.locator('[data-kind="task"]').first();
  const taskRef = (await task.getAttribute("data-ref"))!;
  await task.hover();
  await task.getByRole("button", { name: "Remove from canvas" }).click();
  await expect(canvas.locator(`[data-ref="${taskRef}"]`)).toHaveCount(0);
  // Wait for the save to land before reloading (a reload would abort it).
  await expect.poll(async () => (await canvasOf(page, pid)).canvas.hidden).toContain(taskRef);
  await page.reload();
  await expect(canvas.locator('[data-kind="goal"]').first()).toBeVisible();
  await expect(canvas.locator(`[data-ref="${taskRef}"]`)).toHaveCount(0);
  expect((await canvasOf(page, pid)).canvas.hidden).toContain(taskRef);

  // A new board; drop a card onto it; open it.
  await canvas.getByRole("button", { name: "Board" }).click();
  const boardCard = canvas.locator('[data-kind="board"]');
  await expect(boardCard).toBeVisible();
  const file = canvas.locator('[data-kind="file"]').first();
  const fileRef = (await file.getAttribute("data-ref"))!;
  const fb = (await file.boundingBox())!;
  const bb = (await boardCard.boundingBox())!;
  await page.mouse.move(fb.x + 20, fb.y + 12);
  await page.mouse.down();
  await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 10 });
  await page.mouse.up();
  await expect(canvas.locator(`[data-ref="${fileRef}"]`)).toHaveCount(0);
  await expect(boardCard).toContainText("Board · 1");
  await boardCard.getByRole("button").first().click();
  await expect(canvas.getByRole("navigation", { name: "Board path" })).toContainText("New board");
  await expect(canvas.locator(`[data-ref="${fileRef}"]`)).toBeVisible();
});
