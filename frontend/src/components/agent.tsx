import { Bot, User } from "lucide-react";
import type { Agent, CliId, Mode } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { Tone } from "./ui/badge";

const COLORS: Record<string, string> = {
  indigo: "bg-indigo-600",
  emerald: "bg-emerald-600",
  amber: "bg-amber-500",
  sky: "bg-sky-600",
  violet: "bg-violet-600",
  rose: "bg-rose-600",
  slate: "bg-slate-600",
};
export const AGENT_COLORS = Object.keys(COLORS);

export const PROVIDER_LABEL: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  gemini: "Gemini",
  deepseek: "DeepSeek",
  openai_compatible: "OpenAI-compatible",
  mock: "Mock",
};

export const CLI_LABEL: Record<CliId, string> = {
  claude_code: "Claude Code",
  codex_cli: "Codex CLI",
  antigravity_cli: "Antigravity CLI",
  gemini_cli: "Gemini CLI",
  manual: "Manual Chat",
};

/** What actually answers for this agent in the project's current mode. */
export function engineLabel(agent: Agent, mode: Mode | undefined): string {
  if (mode === "mock") return "Simulated";
  if (mode === "manual") return "Manual Chat";
  if (mode === "live") return `${PROVIDER_LABEL[agent.provider] ?? agent.provider} · ${agent.model}`;
  return `${CLI_LABEL[agent.cli] ?? agent.cli}${agent.cli_model ? ` · ${agent.cli_model}` : ""}`;
}

/** Vendor colours: Anthropic amber, OpenAI emerald, Google sky, DeepSeek indigo, by hand violet. */
const VENDOR_TONE: Record<string, Tone> = {
  claude_code: "amber",
  anthropic: "amber",
  codex_cli: "emerald",
  openai: "emerald",
  antigravity_cli: "sky",
  gemini_cli: "sky",
  gemini: "sky",
  deepseek: "indigo",
  manual: "violet",
};

/** Who actually answered a message: recorded with the message when it completed. Messages written
 * before that was recorded fall back to the agent's current settings. */
export function answeredBy(
  data: Record<string, unknown> | null | undefined,
  agent: Agent,
  mode: Mode | undefined,
): { label: string; tone: Tone; title: string } {
  const provider = typeof data?.provider === "string" ? data.provider : null;
  const via = typeof data?.via === "string" ? data.via : null;
  if (!provider) {
    if (via === "manual") return { label: "Manual Chat", tone: "violet", title: "Relayed by hand" };
    return { label: engineLabel(agent, mode), tone: "zinc", title: "From the agent's current settings" };
  }
  const model = typeof data?.model === "string" && !data.model.endsWith(" default") ? data.model : null;
  const name = CLI_LABEL[provider as CliId] ?? PROVIDER_LABEL[provider] ?? provider;
  const how =
    via === "subscription"
      ? "your subscription"
      : via === "manual"
        ? "relayed by hand"
        : via === "api"
          ? "paid API"
          : via;
  return {
    label: model ? `${name} · ${model}` : name,
    tone: VENDOR_TONE[provider] ?? "zinc",
    title: `Answered by ${name}${model ? ` (${model})` : ""}${how ? `, via ${how}` : ""}`,
  };
}

export function initials(name: string) {
  return name
    .split(/[\s&]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");
}

export function AgentAvatar({ agent, size = "md" }: { agent?: Agent | null; size?: "sm" | "md" }) {
  const dims = size === "sm" ? "h-5 w-5 text-[9px]" : "h-8 w-8 text-[11px]";
  if (!agent)
    return (
      <span
        className={cn(
          "inline-flex shrink-0 items-center justify-center rounded-md bg-zinc-200 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300",
          dims,
        )}
      >
        <Bot className="h-3.5 w-3.5" />
      </span>
    );
  return (
    <span
      title={`${agent.name} (@${agent.handle})`}
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center rounded-md font-semibold text-white",
        dims,
        COLORS[agent.color] ?? COLORS.slate,
      )}
    >
      {initials(agent.name)}
      {agent.status === "working" && size === "md" && (
        <span className="absolute -right-0.5 -bottom-0.5 h-2.5 w-2.5 animate-pulse rounded-full bg-emerald-400 ring-2 ring-white dark:ring-zinc-950" />
      )}
    </span>
  );
}

export function HumanAvatar() {
  return (
    <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900">
      <User className="h-4 w-4" />
    </span>
  );
}
