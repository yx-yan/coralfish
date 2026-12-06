import { describe, expect, it } from "vitest";
import type { GatewayAdapter } from "@/lib/types";
import { offered, setupStep } from "./onboarding";

const adapter = (
  id: string,
  over: Partial<GatewayAdapter> = {},
  auth: Partial<GatewayAdapter["auth"]> = {},
) =>
  ({
    id,
    label: id,
    installed: true,
    enabled: false,
    reason: "Confirm that extra usage is off.",
    compliance: { verdict: "allowed", summary: "", sources: [], checked_on: "" },
    ...over,
    auth: { logged_in: true, method: null, billing: "subscription", detail: "", ...auth },
  }) as GatewayAdapter;

describe("setupStep", () => {
  it("walks install, sign in, API key, verify and ready", () => {
    expect(setupStep(adapter("codex_cli", { installed: false }))).toMatchObject({
      state: "install",
      command: "npm install -g @openai/codex",
    });
    expect(setupStep(adapter("claude_code", { installed: false }))).toMatchObject({
      state: "install",
      link: "https://code.claude.com",
    });
    expect(setupStep(adapter("codex_cli", {}, { logged_in: false }))).toMatchObject({
      state: "sign_in",
      command: "codex login",
    });
    expect(setupStep(adapter("claude_code", {}, { billing: "api" }))).toMatchObject({
      state: "api_key",
      command: "claude",
    });
    expect(setupStep(adapter("antigravity_cli"))).toMatchObject({
      state: "verify",
      detail: "Confirm that extra usage is off.",
    });
    expect(setupStep(adapter("claude_code", { enabled: true }))).toEqual({ state: "ready", text: "Ready" });
  });

  it("offers only CLIs the vendor allows and that have a setup path", () => {
    const list = [
      adapter("claude_code"),
      adapter("gemini_cli", {
        compliance: { verdict: "not_allowed", summary: "", sources: [], checked_on: "" },
      }),
      adapter("codex_cli"),
    ];
    expect(offered(list).map((a) => a.id)).toEqual(["claude_code", "codex_cli"]);
  });
});
