import { agentLook } from "@/lib/agentLook";
import type { Agent, CliId, Mode } from "@/lib/types";
import { AgentMark } from "@/ui/AgentMark";

const PROVIDER_LABEL: Record<string, string> = {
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

export function AgentAvatar({ agent, size = "md" }: { agent?: Agent | null; size?: "sm" | "md" }) {
  const px = size === "sm" ? 18 : 26;
  if (!agent) {
    return (
      <span
        style={{ width: px, height: px }}
        className="inline-flex shrink-0 items-center justify-center rounded-full bg-ros-soft text-[10px] text-ros-muted"
      >
        ?
      </span>
    );
  }
  return (
    <span title={`${agent.name} (@${agent.handle})`} className="inline-flex shrink-0">
      <AgentMark
        {...agentLook(agent.position, agent.color)}
        size={px}
        status={agent.status === "working" ? "working" : "idle"}
      />
    </span>
  );
}
