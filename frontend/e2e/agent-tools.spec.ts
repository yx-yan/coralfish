import { expect, test } from "@playwright/test";

// Step 10b-2 of docs/redesign-v2.md: agent tools, effort and paid-API fields in the Agent sheet;
// Code & runs in the studio.
type AgentRow = {
  id: string;
  name: string;
  enabled: boolean;
  tools: string[];
  reasoning_effort: string | null;
  provider: string;
  model: string;
  max_output_tokens: number;
};

test("agent sheet: tools, effort and paid-API fields; turn an agent back on", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Agent tools" } })).json();
  const pid = project.id as string;
  const agents = async () => (await (await request.get(`/api/projects/${pid}/agents`)).json()) as AgentRow[];
  const [first, second] = await agents();
  const settings = await (await request.get("/api/settings")).json();
  const tool = (settings.tools as { name: string; risk: string }[]).find(
    (t) => t.risk !== "disabled" && !first.tools.includes(t.name),
  )!;
  const provider = (settings.providers as { id: string }[]).find((x) => x.id !== first.provider)!;

  await page.goto(`/next/p/${pid}`);
  await page.getByRole("button", { name: `Edit ${first.name}` }).click();
  const sheet = page.getByRole("dialog", { name: `Edit ${first.name}` });
  await sheet.getByRole("radio", { name: "High" }).click();
  await sheet.locator("summary", { hasText: "Tools" }).click();
  await sheet.getByRole("checkbox", { name: new RegExp(tool.name.replace(".", "\\.")) }).check();
  await sheet.locator("summary", { hasText: "Paid API" }).click();
  await sheet.getByLabel("API provider").selectOption(provider.id);
  await sheet.getByLabel("API model").fill("test-model-1");
  await sheet.getByLabel("Max output tokens per call").fill("8000");
  await sheet.getByRole("button", { name: "Save" }).click();
  await expect(sheet).toBeHidden();
  await expect
    .poll(async () => (await agents()).find((a) => a.id === first.id))
    .toMatchObject({
      reasoning_effort: "high",
      provider: provider.id,
      model: "test-model-1",
      max_output_tokens: 8000,
      tools: expect.arrayContaining([...first.tools, tool.name]),
    });

  // An agent turned off elsewhere is hidden from the studio; New agent lists it with Turn on.
  await request.patch(`/api/projects/${pid}/agents/${second.id}`, { data: { enabled: false } });
  await page.reload();
  const rows = page.getByTestId("agent-row");
  await expect(rows.filter({ hasText: second.name })).toHaveCount(0);
  await page.getByRole("button", { name: "New agent" }).click();
  const add = page.getByRole("dialog", { name: "New agent" });
  await add
    .getByRole("listitem")
    .filter({ hasText: second.name })
    .getByRole("button", { name: "Turn on" })
    .click();
  await expect(rows.filter({ hasText: second.name })).toHaveCount(1);
});

test("code & runs opens from the sidebar", async ({ page, request }) => {
  const project = await (await request.post("/api/projects", { data: { name: "Code study" } })).json();
  await page.goto(`/next/p/${project.id}`);
  await page.getByRole("button", { name: "Code & runs" }).click();
  const sheet = page.getByRole("dialog", { name: "Code & runs" });
  await expect(sheet).toContainText("No repository is attached.");
  await expect(sheet).toContainText("No runs yet.");
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
});
