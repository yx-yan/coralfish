import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { keys } from "./queries";
import type { Message } from "./types";

type ServerEvent = { type: string; data: Record<string, unknown> };

const INVALIDATE: Record<string, string[]> = {
  "task.updated": ["tasks", "dashboard", "branches", "agent-status", "canvas", "worklog"],
  "workflow.updated": ["workflows", "dashboard", "agent-status", "canvas", "worklog"],
  "approval.created": ["approvals", "dashboard", "agent-status", "canvas", "worklog"],
  "approval.updated": ["approvals", "dashboard", "agent-status", "canvas", "worklog"],
  "canvas.updated": ["canvas"],
  "agent.updated": ["agents", "agent-status"],
  "memory.updated": ["memory"],
  "files.updated": ["files", "dashboard", "canvas", "worklog"],
  activity: ["activity"],
  "usage.updated": ["dashboard"],
  "manual.updated": ["manual", "dashboard", "agent-status"],
  "job.updated": ["jobs", "canvas", "worklog"],
};

export function upsertMessage(list: Message[] | undefined, m: Message): Message[] {
  if (!list) return [m];
  const i = list.findIndex((x) => x.id === m.id);
  if (i === -1) return [...list, m];
  const next = list.slice();
  next[i] = m;
  return next;
}

export function appendDelta(list: Message[] | undefined, id: string, text: string): Message[] | undefined {
  if (!list) return list;
  return list.map((m) => (m.id === id ? { ...m, content: m.content + text } : m));
}

export function applyEvent(qc: QueryClient, pid: string, ev: ServerEvent) {
  const mk = keys.of(pid, "messages");
  if (ev.type === "message.created" || ev.type === "message.updated") {
    qc.setQueryData<Message[]>(mk, (old) => upsertMessage(old, ev.data as unknown as Message));
    if (ev.type === "message.updated") {
      qc.invalidateQueries({ queryKey: ["agent-status", pid] });
      qc.invalidateQueries({ queryKey: ["worklog", pid] });
    }
    return;
  }
  if (ev.type === "message.delta") {
    qc.setQueryData<Message[]>(mk, (old) => appendDelta(old, String(ev.data.id), String(ev.data.text)));
    return;
  }
  if (ev.type === "project.updated") {
    qc.invalidateQueries({ queryKey: keys.projects });
    return;
  }
  for (const what of INVALIDATE[ev.type] ?? []) qc.invalidateQueries({ queryKey: [what, pid] });
}

/** Subscribes to the project's SSE stream. On reconnect everything is refetched (the DB is the truth). */
export function useProjectEvents(pid: string | undefined) {
  const qc = useQueryClient();
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    if (!pid) return;
    const es = new EventSource(`/api/projects/${pid}/events`);
    es.onopen = () => {
      setConnected(true);
      qc.invalidateQueries();
    };
    es.onerror = () => setConnected(false);
    es.onmessage = (e) => {
      try {
        applyEvent(qc, pid, JSON.parse(e.data) as ServerEvent);
      } catch {
        /* ignore malformed event */
      }
    };
    return () => es.close();
  }, [pid, qc]);
  return connected;
}
