import { useSyncExternalStore } from "react";

/** The studio's breakpoint (Tailwind `lg`): below it the sidebar becomes a strip, the canvas a card list
 * and the drawer a bottom sheet (docs/redesign-v2.md 7). Without matchMedia (tests) the screen is wide. */
const QUERY = "(min-width: 1024px)";

const subscribe = (on: () => void) => {
  if (typeof window.matchMedia !== "function") return () => {};
  const mq = window.matchMedia(QUERY);
  mq.addEventListener("change", on);
  return () => mq.removeEventListener("change", on);
};
const wide = () => typeof window.matchMedia !== "function" || window.matchMedia(QUERY).matches;

export function useWide(): boolean {
  return useSyncExternalStore(subscribe, wide, () => true);
}
