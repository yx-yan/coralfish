import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import type { Agent, Message } from "@/lib/types";
import { Drawer } from "./Drawer";

afterEach(cleanup);

const agent = (id: string, name: string, position: number): Agent =>
  ({
    id,
    name,
    handle: id,
    position,
    role: "researcher",
    enabled: true,
    cli: "claude_code",
    cli_model: null,
  }) as Agent;
const agents = [agent("mgr", "Research Manager", 0), agent("eng", "Engineer", 2)];
const msg = (
  id: string,
  thread: string,
  author: Message["author_type"],
  content: string,
  agent_id: string | null = null,
) =>
  ({
    id,
    thread,
    author_type: author,
    agent_id,
    content,
    status: "complete",
    kind: "chat",
    data: {},
    simulated: false,
    workflow_id: null,
    task_id: null,
    created_at: "2026-12-06T10:00:00Z",
  }) as Message;

function show(thread: string, messages: Message[]) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <Drawer
          pid="prj_1"
          mode="mock"
          thread={thread}
          onThread={() => {}}
          agents={agents}
          status={[]}
          messages={messages}
          onShowWaiting={() => {}}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const all = [
  msg("1", "team", "user", "Hello team"),
  msg("2", "team", "agent", "Hi from the manager", "mgr"),
  msg("3", "eng", "user", "Why no battery wear?"),
  msg("4", "eng", "agent", "To keep the first run clean.", "eng"),
];

describe("Drawer", () => {
  it("shows only the selected thread", () => {
    show("team", all);
    const log = screen.getByTestId("drawer-log");
    expect(log).toHaveTextContent("Hello team");
    expect(log).not.toHaveTextContent("battery wear");
    expect(screen.getByRole("button", { name: "Goal" })).toBeInTheDocument();
    cleanup();

    show("eng", all);
    expect(screen.getByTestId("drawer-log")).toHaveTextContent("To keep the first run clean.");
    expect(screen.getByTestId("drawer-log")).not.toHaveTextContent("Hello team");
    expect(screen.getByRole("button", { name: "Back to team" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Goal" })).toBeNull(); // goals go to the team
    expect(screen.getByLabelText("Message Engineer")).toBeInTheDocument();
  });

  it("folds long agent text", () => {
    show("team", [msg("5", "team", "agent", "word ".repeat(400), "mgr")]);
    const toggle = screen.getByRole("button", { name: "Show all" });
    fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Show less" })).toBeInTheDocument();
  });
});
