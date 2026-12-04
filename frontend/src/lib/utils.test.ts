import { describe, expect, it } from "vitest";
import { bytes, orUnavailable, timeAgo } from "./utils";

describe("utils", () => {
  it("never turns a missing metric into zero", () => {
    expect(orUnavailable(null)).toBe("unavailable");
    expect(orUnavailable(undefined)).toBe("unavailable");
    expect(orUnavailable(0)).toBe("0");
  });
  it("formats sizes and relative times", () => {
    expect(bytes(2048)).toBe("2.0 KB");
    const now = Date.parse("2026-12-04T12:00:00Z");
    expect(timeAgo("2026-12-04T11:58:00Z", now)).toBe("2m ago");
  });
});
