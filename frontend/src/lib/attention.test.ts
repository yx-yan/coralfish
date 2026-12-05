import { describe, expect, it } from "vitest";
import { attentionSummary, readNotifyPref, titleFor } from "./attention";

describe("attention", () => {
  it("summarises what waits for the human", () => {
    expect(attentionSummary(0, 0)).toBe("");
    expect(attentionSummary(1, 0)).toBe("1 approval waiting for you");
    expect(attentionSummary(2, 1)).toBe("2 approvals and 1 manual prompt waiting for you");
  });
  it("puts the count in the tab title only when something waits", () => {
    expect(titleFor(0, "Coralfish")).toBe("Coralfish");
    expect(titleFor(3, "Coralfish")).toBe("(3) Coralfish");
  });
  it("migrates the legacy researchos.notify storage key once", () => {
    localStorage.clear();
    localStorage.setItem("researchos.notify", "on");
    expect(readNotifyPref()).toBe("on");
    expect(localStorage.getItem("coralfish.notify")).toBe("on");
    expect(localStorage.getItem("researchos.notify")).toBeNull();
  });
});
