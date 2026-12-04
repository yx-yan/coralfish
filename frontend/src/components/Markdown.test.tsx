import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Markdown } from "./Markdown";

describe("Markdown", () => {
  it("renders math and tables but never raw HTML", () => {
    const { container } = render(
      <Markdown>
        {
          "Energy $E=mc^2$\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n<script>alert(1)</script><img src=x onerror=alert(1)>"
        }
      </Markdown>,
    );
    expect(container.querySelector(".katex")).not.toBeNull();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
  });
});
