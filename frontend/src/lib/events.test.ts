import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { appendDelta, applyEvent, refetchProject, upsertMessage } from "./events";
import { keys } from "./queries";
import type { Message } from "./types";

const msg = (id: string, content = ""): Message => ({
  id,
  workflow_id: null,
  task_id: null,
  author_type: "agent",
  agent_id: "a",
  kind: "chat",
  content,
  data: {},
  status: "streaming",
  simulated: true,
  thread: "team",
  created_at: "2026-12-04T00:00:00Z",
});

describe("message cache updates", () => {
  it("upserts by id", () => {
    const list = upsertMessage([msg("1")], msg("2"));
    expect(list.map((m) => m.id)).toEqual(["1", "2"]);
    expect(upsertMessage(list, { ...msg("1"), content: "x" })[0].content).toBe("x");
  });

  it("appends streamed text only to the matching message", () => {
    const out = appendDelta([msg("1", "He"), msg("2", "")], "1", "llo")!;
    expect(out[0].content).toBe("Hello");
    expect(out[1].content).toBe("");
  });

  it("applies SSE events to the query cache", () => {
    const qc = new QueryClient();
    applyEvent(qc, "p1", { type: "message.created", data: msg("1") as unknown as Record<string, unknown> });
    applyEvent(qc, "p1", { type: "message.delta", data: { id: "1", text: "Hi" } });
    expect(qc.getQueryData<Message[]>(keys.of("p1", "messages"))?.[0].content).toBe("Hi");
  });

  it("refetches only this project when events were dropped", async () => {
    const qc = new QueryClient();
    for (const p of ["p1", "p2"]) qc.setQueryData(keys.of(p, "messages"), [msg("1")]);
    await refetchProject(qc, "p1");
    expect(qc.getQueryState(keys.of("p1", "messages"))?.isInvalidated).toBe(true);
    expect(qc.getQueryState(keys.of("p2", "messages"))?.isInvalidated).toBe(false);
  });
});
