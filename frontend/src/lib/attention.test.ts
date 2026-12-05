import { describe, expect, it } from "vitest";
import { attentionSummary, titleFor } from "./attention";

describe("attention", () => {
  it("summarises what waits for the human", () => {
    expect(attentionSummary(0, 0)).toBe("");
    expect(attentionSummary(1, 0)).toBe("1 approval waiting for you");
    expect(attentionSummary(2, 1)).toBe("2 approvals and 1 manual prompt waiting for you");
  });
  it("puts the count in the tab title only when something waits", () => {
    expect(titleFor(0, "ResearchOS")).toBe("ResearchOS");
    expect(titleFor(3, "ResearchOS")).toBe("(3) ResearchOS");
  });
});
