import { Bot, User } from "lucide-react";
import type { Agent } from "@/lib/types";
import { cn } from "@/lib/utils";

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
