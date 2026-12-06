import { useState } from "react";
import { useSearchParams } from "react-router";

export type ViewParams = readonly [URLSearchParams, (next: Record<string, string>) => void];

/** What a view shows (a selected file, a folder): in the URL on a page of its own, in local state
 * inside a sheet, so opening the sheet never rewrites the studio's address. */
export function useViewParams(local: boolean, initial?: Record<string, string>): ViewParams {
  const [search, setSearch] = useSearchParams();
  const [state, setState] = useState(() => new URLSearchParams(initial));
  return local ? [state, (next) => setState(new URLSearchParams(next))] : [search, (next) => setSearch(next)];
}
