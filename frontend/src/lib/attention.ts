import { useEffect, useRef, useSyncExternalStore } from "react";

/** What needs the human now: pending approvals (including experiment runs) and manual prompts. */
export function attentionSummary(approvals: number, manual: number): string {
  const parts = [];
  if (approvals) parts.push(`${approvals} approval${approvals === 1 ? "" : "s"}`);
  if (manual) parts.push(`${manual} manual prompt${manual === 1 ? "" : "s"}`);
  return parts.length ? `${parts.join(" and ")} waiting for you` : "";
}

export function titleFor(count: number, base: string): string {
  return count > 0 ? `(${count}) ${base}` : base;
}

const KEY = "coralfish.notify";
// Legacy localStorage key before the rename to Coralfish; read once and moved.
const LEGACY_KEY = "researchos.notify";
const supported = () => typeof window !== "undefined" && "Notification" in window;

export function readNotifyPref(storage: Storage = localStorage): string | null {
  const current = storage.getItem(KEY);
  if (current !== null) return current;
  const legacy = storage.getItem(LEGACY_KEY);
  if (legacy !== null) {
    storage.setItem(KEY, legacy);
    storage.removeItem(LEGACY_KEY);
  }
  return legacy;
}

export type DesktopAlerts = {
  supported: boolean;
  on: boolean;
  blocked: boolean;
  toggle: () => Promise<void>;
};

// One switch for the whole page: the settings toggle and the title/alert hook read the same value.
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};
const alertsOn = () => supported() && Notification.permission === "granted" && readNotifyPref() === "on";

/** Desktop alerts are opt-in: the browser's permission and the user's own switch. */
export function useDesktopAlerts(): DesktopAlerts {
  const on = useSyncExternalStore(subscribe, alertsOn, () => false);
  const blocked = supported() && Notification.permission === "denied";
  const toggle = async () => {
    if (!supported()) return;
    if (on) {
      localStorage.setItem(KEY, "off");
    } else {
      const permission =
        Notification.permission === "default"
          ? await Notification.requestPermission()
          : Notification.permission;
      localStorage.setItem(KEY, permission === "granted" ? "on" : "off");
    }
    listeners.forEach((l) => l());
  };
  return { supported: supported(), on, blocked, toggle };
}

/** Puts the count in the tab title, and raises a desktop alert when it grows while the tab is hidden. */
export function useAttention(approvals: number, manual: number, alerts: boolean) {
  const base = useRef(
    typeof document !== "undefined" ? document.title.replace(/^\(\d+\) /, "") : "Coralfish",
  );
  const prev = useRef<number | null>(null);
  const count = approvals + manual;
  useEffect(() => {
    document.title = titleFor(count, base.current);
    const before = prev.current;
    prev.current = count;
    if (before === null || count <= before || !alerts || !supported() || !document.hidden) return;
    new Notification("Coralfish", {
      body: attentionSummary(approvals, manual),
      tag: "coralfish-attention",
    });
  }, [count, approvals, manual, alerts]);
}
