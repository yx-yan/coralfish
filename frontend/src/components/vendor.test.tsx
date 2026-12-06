import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Agent } from "@/lib/types";
import { engineLabel } from "./agent";
import { Meter } from "./PlanUsage";

const agent = { cli: "codex_cli", cli_model: null, provider: "deepseek", model: "x" } as unknown as Agent;

describe("engineLabel", () => {
  it("describes what answers for each project mode", () => {
    expect(engineLabel(agent, "mock")).toBe("Simulated");
    expect(engineLabel(agent, "manual")).toBe("Manual Chat");
    expect(engineLabel(agent, "subscription")).toBe("Codex CLI");
    expect(engineLabel({ ...agent, cli: "claude_code", cli_model: "sonnet" }, "subscription")).toBe(
      "Claude Code · sonnet",
    );
    expect(engineLabel(agent, "live")).toBe("DeepSeek · x");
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
