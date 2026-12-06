import { defineConfig, devices } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// The backend serves the built frontend (`npm run build` first) from a throwaway data directory.
const dataDir = process.env.E2E_DATA_DIR ?? mkdtempSync(join(tmpdir(), "coralfish-e2e-"));
const python = process.env.PYTHON ?? ".venv/bin/python";
const port = Number(process.env.E2E_PORT ?? 8766);

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: `http://127.0.0.1:${port}`, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } }, testIgnore: /mobile/ },
    { name: "mobile", use: { ...devices["Pixel 7"] }, testMatch: /mobile/ },
  ],
  webServer: {
    command: `${python} -m app`,
    cwd: "../backend",
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    env: {
      CORALFISH_DATA_DIR: dataDir,
      CORALFISH_PROJECTS_DIR: process.env.E2E_PROJECTS_DIR ?? mkdtempSync(join(tmpdir(), "coralfish-e2e-projects-")),
      CORALFISH_PORT: String(port),
      CORALFISH_MOCK_DELAY_MS: process.env.E2E_MOCK_DELAY_MS ?? "2",
      CORALFISH_FRONTEND_DIST: join(process.cwd(), "dist"),
      // Never a vendor CLI installed on this machine: every run sees the same "not installed" state.
      CORALFISH_CLAUDE_BIN: join(dataDir, "no-cli", "claude"),
      CORALFISH_CODEX_BIN: join(dataDir, "no-cli", "codex"),
      CORALFISH_GEMINI_BIN: join(dataDir, "no-cli", "gemini"),
      CORALFISH_ANTIGRAVITY_BIN: join(dataDir, "no-cli", "agy"),
    },
  },
});
