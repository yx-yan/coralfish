import type { GatewayAdapter } from "@/lib/types";

/** Where one subscription CLI stands on this Mac, and the one thing to do next (Get started panel). */
export type SetupStep =
  | { state: "ready"; text: string }
  | { state: "install"; text: string; command?: string; link?: string }
  | { state: "sign_in"; text: string; command: string }
  | { state: "api_key"; text: string; command: string }
  | { state: "verify"; text: string; detail: string };

const HOW: Record<string, { install: { command?: string; link?: string }; signIn: string }> = {
  claude_code: { install: { link: "https://code.claude.com" }, signIn: "claude" },
  codex_cli: { install: { command: "npm install -g @openai/codex" }, signIn: "codex login" },
  antigravity_cli: {
    install: { link: "https://antigravity.google/docs/getting-started" },
    signIn: "agy",
  },
};

/** CLIs the panel offers: allowed by their vendor's terms and with a known setup path. */
export const offered = (adapters: GatewayAdapter[]) =>
  adapters.filter((a) => a.compliance.verdict !== "not_allowed" && a.id in HOW);

export function setupStep(a: GatewayAdapter): SetupStep {
  const how = HOW[a.id];
  if (a.enabled) return { state: "ready", text: "Ready" };
  if (!a.installed) return { state: "install", text: "Not installed", ...how?.install };
  if (a.auth.billing === "api")
    return {
      state: "api_key",
      text: "Signed in with an API key. Sign in with your subscription instead",
      command: how?.signIn ?? "",
    };
  if (a.auth.logged_in === false) return { state: "sign_in", text: "Sign in", command: how?.signIn ?? "" };
  // Installed and signed in: what is left (one probe, or confirming extra usage) happens in Engines.
  return { state: "verify", text: "Signed in. Verify it once with one tiny real call", detail: a.reason };
}
