import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Step 4 of docs/redesign-v2.md: the Projects home and the New project sheet, both placements.
test("create a project in its own folder; it opens in the studio", async ({ page, request }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "New project" }).click();
  const sheet = page.getByRole("dialog", { name: "New project" });
  await sheet.getByLabel("Name", { exact: true }).fill("Battery wear study");
  await expect(sheet.getByTestId("folder-tree")).toContainText("battery-wear-study/");
  await sheet.getByRole("button", { name: "Create" }).click();

  await expect(page).toHaveURL(/\/p\/prj_/);
  await expect(page.getByRole("link", { name: "All projects" })).toContainText("Battery wear study");
  const pid = page.url().split("/").pop()!;
  const project = await (await request.get(`/api/projects/${pid}`)).json();
  expect(project.folder.placement).toBe("own");
  expect(existsSync(join(project.folder.path, "canvas.json"))).toBe(true);

  await page.getByRole("link", { name: "All projects" }).click();
  await expect(page.getByTestId("project-card").filter({ hasText: "Battery wear study" })).toBeVisible();
});

test("create a project inside a repository", async ({ page, request }) => {
  const repo = join(mkdtempSync(join(tmpdir(), "coralfish-e2e-repo-")), "thesis");
  mkdirSync(join(repo, "src"), { recursive: true });
  writeFileSync(join(repo, "src", "model.py"), "x = 1\n");
  const env = { ...process.env, GIT_AUTHOR_NAME: "t", GIT_AUTHOR_EMAIL: "t@example.com" };
  const git = (...args: string[]) =>
    execFileSync("git", args, {
      cwd: repo,
      env: { ...env, GIT_COMMITTER_NAME: "t", GIT_COMMITTER_EMAIL: "t@example.com" },
    });
  git("init", "-q");
  git("add", "src");
  git("commit", "-qm", "init");

  await page.goto("/");
  await page.getByRole("button", { name: "New project" }).click();
  const sheet = page.getByRole("dialog", { name: "New project" });
  await sheet.getByLabel("Name", { exact: true }).fill("EV study");
  await sheet.getByRole("button", { name: /Inside a repo/ }).click();
  await sheet.getByLabel("Repository").fill(repo);
  await expect(sheet.getByTestId("folder-tree")).toContainText("research/");
  await expect(sheet.getByTestId("folder-tree")).toContainText("ev-study/");
  await sheet.getByRole("button", { name: "Create" }).click();

  await expect(page).toHaveURL(/\/p\/prj_/);
  const pid = page.url().split("/").pop()!;
  const project = await (await request.get(`/api/projects/${pid}`)).json();
  expect(project.folder.placement).toBe("repo");
  expect(existsSync(join(repo, "research", "ev-study", "README.md"))).toBe(true);
});

test("a refused place is explained before creating", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "New project" }).click();
  const sheet = page.getByRole("dialog", { name: "New project" });
  await sheet.getByLabel("Name", { exact: true }).fill("x");
  await sheet.getByRole("button", { name: /Inside a repo/ }).click();
  await sheet.getByLabel("Repository").fill("/definitely/not/here");
  await expect(sheet.getByRole("status")).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Create" })).toBeDisabled();
});

// ADR 0011: open an existing folder and work in it in place.
test("open an existing folder as a project; its files stay where they are", async ({ page, request }) => {
  const folder = join(mkdtempSync(join(tmpdir(), "coralfish-e2e-folder-")), "essay");
  mkdirSync(join(folder, "drafts"), { recursive: true });
  writeFileSync(join(folder, "drafts", "intro.md"), "# Intro\n");

  await page.goto("/");
  await page.getByRole("button", { name: "New project" }).click();
  const sheet = page.getByRole("dialog", { name: "New project" });
  await sheet.getByRole("button", { name: /Open a folder/ }).click();
  await sheet.getByLabel("Folder", { exact: true }).fill(folder);
  await expect(sheet.getByTestId("folder-tree")).toContainText("your files, as they are");
  await expect(sheet.getByLabel("Name", { exact: true })).toHaveAttribute("placeholder", "essay");
  await sheet.getByRole("button", { name: "Create" }).click();

  await expect(page).toHaveURL(/\/p\/prj_/);
  const pid = page.url().split("/").pop()!;
  const project = await (await request.get(`/api/projects/${pid}`)).json();
  expect(project.name).toBe("essay");
  expect(project.folder.placement).toBe("folder");
  expect(existsSync(join(folder, ".coralfish", "project.json"))).toBe(true);
  expect(existsSync(join(folder, "README.md"))).toBe(false);
  const files = await (await request.get(`/api/projects/${pid}/files`)).json();
  expect(files.map((f: { path: string }) => f.path)).toContain("drafts/intro.md");
});

test("get started: each CLI's next step, engines, and Mock when nothing is set up", async ({ page }) => {
  await page.goto("/");
  const panel = page.getByTestId("get-started");
  // The test server points every CLI at a missing binary: nothing is installed.
  await expect(panel.getByTestId("setup-codex_cli")).toContainText("npm install -g @openai/codex");
  await expect(
    panel.getByTestId("setup-claude_code").getByRole("link", { name: "Install it" }),
  ).toHaveAttribute("href", "https://code.claude.com");
  await expect(panel.getByTestId("setup-gemini_cli")).toHaveCount(0); // disabled by policy, not offered
  await expect(panel.getByRole("link", { name: /open Demo/ })).toBeVisible();

  await panel.getByRole("button", { name: "Engine details" }).click();
  const engines = page.getByRole("dialog", { name: "Engines" });
  await expect(engines.getByTestId("gateway-codex_cli")).toContainText("Installed: no");
  await page.keyboard.press("Escape");

  // A new project starts in Mock while no CLI is ready.
  await page.getByRole("button", { name: "New project" }).click();
  const sheet = page.getByRole("dialog", { name: "New project" });
  await expect(sheet.getByRole("button", { name: /Your subscriptions/ })).toBeDisabled();
  await expect(sheet.getByRole("button", { name: /^Mock/ })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");

  // Hidden for good, and Engines stays one click away.
  await panel.getByRole("button", { name: "Hide Get started" }).click();
  await expect(panel).toBeHidden();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  await expect(page.getByTestId("get-started")).toHaveCount(0);
  await page.getByRole("button", { name: "Engines", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Engines" })).toBeVisible();
});
