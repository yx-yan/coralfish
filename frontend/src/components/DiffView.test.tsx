import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

const exact = { normalizer: (s: string) => s };
import { DiffView } from "@/app/panels/Code";

describe("DiffView", () => {
  it("colours added and removed lines but not file headers", () => {
    render(<DiffView text={"--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-    return -x\n+    return x"} />);
    expect(screen.getByText("+    return x", exact).className).toContain("emerald");
    expect(screen.getByText("-    return -x", exact).className).toContain("red");
    expect(screen.getByText("+++ b/x.py", exact).className).not.toContain("emerald");
  });
});
