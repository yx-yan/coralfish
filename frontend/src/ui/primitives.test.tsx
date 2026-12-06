import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentLook } from "@/lib/agentLook";
import { AgentMark } from "./AgentMark";
import { Peek } from "./Peek";
import { Popover } from "./Popover";
import { Sheet } from "./Sheet";
import { ThemeToggle } from "./ThemeToggle";

afterEach(cleanup);

describe("agentLook", () => {
  it("assigns shapes and tones by position and cycles", () => {
    expect(agentLook(0)).toEqual({ shape: "circle", tone: 1 });
    expect(agentLook(1)).toEqual({ shape: "triangle", tone: 2 });
    expect(agentLook(2)).toEqual({ shape: "half", tone: 3 });
    expect(agentLook(3)).toEqual({ shape: "square", tone: 4 });
    expect(agentLook(4)).toEqual({ shape: "diamond", tone: 5 });
    expect(agentLook(5)).toEqual({ shape: "circle", tone: 6 });
    expect(agentLook(6)).toEqual({ shape: "triangle", tone: 1 });
    expect(agentLook(-3)).toEqual(agentLook(0));
  });

  it("uses the tone the human picked, keeps the shape, and ignores older colour names", () => {
    expect(agentLook(0, "tone-4")).toEqual({ shape: "circle", tone: 4 });
    expect(agentLook(2, "tone-6")).toEqual({ shape: "half", tone: 6 });
    expect(agentLook(1, "indigo")).toEqual(agentLook(1));
    expect(agentLook(1, "tone-7")).toEqual(agentLook(1));
    expect(agentLook(1, null)).toEqual(agentLook(1));
  });
});

describe("AgentMark", () => {
  it("names the agent and its status, and draws the status", () => {
    const { rerender } = render(<AgentMark {...agentLook(3)} status="working" label="Engineer" />);
    expect(screen.getByRole("img", { name: "Engineer, working" })).toHaveAttribute("data-shape", "square");
    expect(screen.getByTestId("working-ring")).toBeInTheDocument();
    expect(screen.queryByTestId("needs-dot")).toBeNull();

    rerender(<AgentMark {...agentLook(3)} status="needs" label="Engineer" />);
    expect(screen.getByRole("img", { name: "Engineer, needs you" })).toBeInTheDocument();
    expect(screen.getByTestId("needs-dot")).toBeInTheDocument();
    expect(screen.queryByTestId("working-ring")).toBeNull();

    rerender(<AgentMark {...agentLook(3)} label="Engineer" />);
    expect(screen.getByRole("img", { name: "Engineer" })).toBeInTheDocument();
    expect(screen.queryByTestId("needs-dot")).toBeNull();
  });

  it("is decorative without a label", () => {
    const { container } = render(<AgentMark {...agentLook(0)} />);
    expect(screen.queryByRole("img")).toBeNull();
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
  });
});

describe("ThemeToggle", () => {
  afterEach(() => {
    document.documentElement.classList.remove("dark");
    localStorage.clear();
  });

  it("switches the shared theme and remembers it", () => {
    render(<ThemeToggle />);
    fireEvent.click(screen.getByRole("button", { name: "Dark theme" }));
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem("theme")).toBe("dark");
    fireEvent.click(screen.getByRole("button", { name: "Light theme" }));
    expect(document.documentElement).not.toHaveClass("dark");
    expect(localStorage.getItem("theme")).toBe("light");
  });
});

describe("Peek", () => {
  it("shows on hover and focus, hides on leave and Escape", () => {
    render(
      <Peek content="Step 4 of 5">
        <button type="button">Engineer</button>
      </Peek>,
    );
    const trigger = screen.getByRole("button", { name: "Engineer" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.mouseEnter(trigger.parentElement!);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Step 4 of 5");
    fireEvent.mouseLeave(trigger.parentElement!);
    expect(screen.queryByRole("tooltip")).toBeNull();
    act(() => trigger.focus());
    expect(screen.getByRole("tooltip")).toBeInTheDocument();
    fireEvent.keyDown(trigger, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});

function SheetHarness({ onClose }: { onClose: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <MemoryRouter>
      <button type="button" onClick={() => setOpen(true)}>
        Open
      </button>
      <Sheet
        open={open}
        label="New project"
        onClose={() => {
          onClose();
          setOpen(false);
        }}
      >
        <input aria-label="Name" />
        <button type="button">Create</button>
      </Sheet>
    </MemoryRouter>
  );
}

describe("Sheet", () => {
  it("is a modal dialog: focus moves in, Tab stays inside, Escape closes and focus returns", () => {
    const onClose = vi.fn();
    render(<SheetHarness onClose={onClose} />);
    const opener = screen.getByRole("button", { name: "Open" });
    act(() => opener.focus());
    fireEvent.click(opener);
    const dialog = screen.getByRole("dialog", { name: "New project" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    const name = screen.getByRole("textbox", { name: "Name" });
    expect(name).toHaveFocus();

    const create = screen.getByRole("button", { name: "Create" });
    act(() => create.focus());
    fireEvent.keyDown(create, { key: "Tab" });
    expect(name).toHaveFocus();
    fireEvent.keyDown(name, { key: "Tab", shiftKey: true });
    expect(create).toHaveFocus();

    fireEvent.keyDown(create, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(opener).toHaveFocus();
  });

  it("closes on Escape when focus left the panel, and only the top sheet", () => {
    const outer = vi.fn();
    const inner = vi.fn();
    render(
      <>
        <Sheet open onClose={outer} label="Outer">
          <button type="button">A</button>
        </Sheet>
        <Sheet open onClose={inner} label="Inner">
          <button type="button">B</button>
        </Sheet>
      </>,
    );
    act(() => (document.activeElement as HTMLElement | null)?.blur());
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(inner).toHaveBeenCalledTimes(1);
    expect(outer).not.toHaveBeenCalled();
  });

  it("closes from the scrim", () => {
    const onClose = vi.fn();
    render(<SheetHarness onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    fireEvent.click(screen.getByTestId("sheet-scrim"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("Popover", () => {
  it("closes on Escape after focus fell to the body, and returns focus to its button", () => {
    render(
      <Popover trigger="Model" label="Model for Scout">
        <button type="button">Use</button>
      </Popover>,
    );
    const trigger = screen.getByRole("button", { name: "Model for Scout" });
    fireEvent.click(trigger);
    expect(screen.getByRole("dialog", { name: "Model for Scout" })).toBeTruthy();
    (document.activeElement as HTMLElement | null)?.blur(); // a clicked control re-rendered
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Model for Scout" })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("leaves Escape alone while another control has focus", () => {
    render(
      <>
        <Popover trigger="Model" label="Model for Scout">
          <span>panel</span>
        </Popover>
        <input aria-label="elsewhere" />
      </>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Model for Scout" }));
    const other = screen.getByLabelText("elsewhere");
    other.focus();
    fireEvent.keyDown(other, { key: "Escape" });
    expect(screen.getByRole("dialog", { name: "Model for Scout" })).toBeTruthy();
  });

  it("inside a sheet, Escape closes the popover first, then the sheet", () => {
    const onClose = vi.fn();
    render(
      <Sheet open onClose={onClose} label="Agent" title="Agent">
        <Popover trigger="Model" label="Model for Scout">
          <button type="button">Use</button>
        </Popover>
      </Sheet>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Model for Scout" }));
    screen.getByRole("button", { name: "Use" }).focus();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Model for Scout" })).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });
});
