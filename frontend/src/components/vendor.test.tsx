import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Agent } from "@/lib/types";
import { answeredBy } from "./agent";
import { Meter } from "./PlanUsage";

const agent = { cli: "codex_cli", cli_model: null, provider: "deepseek", model: "x" } as unknown as Agent;

describe("answeredBy", () => {
  it("uses what was recorded with the message, not the agent's current settings", () => {
    const a = answeredBy(
      { provider: "claude_code", model: "sonnet", via: "subscription" },
      agent,
      "subscription",
    );
    expect(a.label).toBe("Claude Code · sonnet");
    expect(a.tone).toBe("amber");
    expect(a.title).toContain("via your subscription");
  });
  it("hides a CLI's default model label and marks relayed replies", () => {
    expect(
      answeredBy(
        { provider: "codex_cli", model: "codex_cli default", via: "subscription" },
        agent,
        "subscription",
      ).label,
    ).toBe("Codex CLI");
    expect(answeredBy({ provider: "manual", via: "manual" }, agent, "subscription").tone).toBe("violet");
  });
  it("falls back to the agent's settings for older messages", () => {
    const a = answeredBy({}, agent, "subscription");
    expect(a.label).toBe("Codex CLI");
    expect(a.tone).toBe("zinc");
  });
});

describe("Meter", () => {
  it("shows the share used, or Unknown when the CLI did not report it", () => {
    render(<Meter name="five_hour" w={{ utilization: 0.93, resets_at: null, status: "allowed" }} />);
    expect(screen.getByText("93%")).toBeTruthy();
    expect(screen.getByRole("meter", { name: "5-hour window used" }).getAttribute("aria-valuenow")).toBe(
      "93",
    );
    render(<Meter name="seven_day" w={{ utilization: null, resets_at: null, status: null }} />);
    expect(screen.getByText("Unknown")).toBeTruthy();
  });
});
