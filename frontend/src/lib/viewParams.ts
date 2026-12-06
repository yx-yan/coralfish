import { useState } from "react";

export type ViewParams = readonly [URLSearchParams, (next: Record<string, string>) => void];

/** What the Files sheet shows (a selected file, a repository folder), in local state so browsing never
 * rewrites the studio's address. */
export function useViewParams(initial?: Record<string, string>): ViewParams {
  const [state, setState] = useState(() => new URLSearchParams(initial));
  return [state, (next) => setState(new URLSearchParams(next))];
}
