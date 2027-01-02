import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { keys } from "./queries";
import type { CanvasState, Message } from "./types";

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
  const i = list.findIndex((m) => m.id === id);
  if (i === -1) return list;
  const next = list.slice();
  next[i] = { ...next[i], content: next[i].content + text };
  return next;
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
  if (ev.type === "canvas.updated" && typeof ev.data.version === "string") {
    const cur = qc.getQueryData<CanvasState>(keys.of(pid, "canvas"));
    if (cur?.version === ev.data.version) return;
  }
  for (const what of INVALIDATE[ev.type] ?? []) qc.invalidateQueries({ queryKey: [what, pid] });
}

/** Refetches everything the project shows: after a reconnect, or when the server dropped events. */
export function refetchProject(qc: QueryClient, pid: string) {
  return qc.invalidateQueries({ predicate: (q) => q.queryKey[1] === pid || q.queryKey[0] === "projects" });
}

/** Subscribes to the project's SSE stream, coalescing rapid deltas per frame and invalidation bursts. */
export function useProjectEvents(pid: string | undefined) {
  const qc = useQueryClient();
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    if (!pid) return;
    const es = new EventSource(`/api/projects/${pid}/events`);
    let hadError = false;
    const pendingDeltas = new Map<string, string>();
    let rafId = 0;
    const pendingKeys = new Set<string>();
    let invTimer = 0;

    const flushDeltas = () => {
      rafId = 0;
      if (!pendingDeltas.size) return;
      const batch = Array.from(pendingDeltas.entries());
      pendingDeltas.clear();
      qc.setQueryData<Message[]>(keys.of(pid, "messages"), (old) => {
        if (!old) return old;
        let next = old;
        for (const [id, text] of batch) next = appendDelta(next, id, text) ?? next;
        return next;
      });
    };

    const flushInvalidations = () => {
      invTimer = 0;
      for (const what of pendingKeys) qc.invalidateQueries({ queryKey: [what, pid] });
      pendingKeys.clear();
    };

    const scheduleInvalidation = (names: string[]) => {
      for (const n of names) pendingKeys.add(n);
      if (!invTimer) invTimer = window.setTimeout(flushInvalidations, 40);
    };

    es.onopen = () => {
      setConnected(true);
      if (hadError) {
        hadError = false;
        refetchProject(qc, pid);
      }
    };
    es.onerror = () => {
      hadError = true;
      setConnected(false);
    };
    es.onmessage = (e) => {
      let ev: ServerEvent;
      try {
        ev = JSON.parse(e.data) as ServerEvent;
      } catch {
        return;
      }
      if (ev.type === "resync") {
        pendingDeltas.clear();
        refetchProject(qc, pid);
        return;
      }
      if (ev.type === "message.delta") {
        const id = String(ev.data.id);
        pendingDeltas.set(id, (pendingDeltas.get(id) ?? "") + String(ev.data.text));
        if (!rafId) rafId = requestAnimationFrame(flushDeltas);
        return;
      }
      if (ev.type === "message.created" || ev.type === "message.updated") {
        if (rafId) {
          cancelAnimationFrame(rafId);
          flushDeltas();
        }
        qc.setQueryData<Message[]>(keys.of(pid, "messages"), (old) =>
          upsertMessage(old, ev.data as unknown as Message),
        );
        if (ev.type === "message.updated") scheduleInvalidation(["agent-status", "worklog"]);
        return;
      }
      if (ev.type === "project.updated") {
        qc.invalidateQueries({ queryKey: keys.projects });
        return;
      }
      if (ev.type === "canvas.updated" && typeof ev.data.version === "string") {
        const cur = qc.getQueryData<CanvasState>(keys.of(pid, "canvas"));
        if (cur?.version === ev.data.version) return;
      }
      const targets = INVALIDATE[ev.type];
      if (targets) scheduleInvalidation(targets);
    };
    return () => {
      es.close();
      if (rafId) cancelAnimationFrame(rafId);
      if (invTimer) clearTimeout(invTimer);
    };
  }, [pid, qc]);
  return connected;
}
