/** How an agent looks in v2 (docs/redesign-v2.md, "Agent identity"): a shape chosen by the agent's
 * position in the team, and one of six colour tones, chosen by position unless the human picked one
 * (stored in `Agent.color` as "tone-1" ... "tone-6"; the older colour names mean "by position"). */
export type AgentShape = "circle" | "triangle" | "half" | "square" | "diamond";
export type AgentTone = 1 | 2 | 3 | 4 | 5 | 6;
export type AgentLook = { shape: AgentShape; tone: AgentTone };

const SHAPES: AgentShape[] = ["circle", "triangle", "half", "square", "diamond"];
export const TONES = 6;

/** The tone the human picked, or null for "by position". */
export function pickedTone(color: string | null | undefined): AgentTone | null {
  const m = /^tone-([1-6])$/.exec(color ?? "");
  return m ? (Number(m[1]) as AgentTone) : null;
}

export const toneValue = (tone: AgentTone) => `tone-${tone}`;

export function agentLook(position: number, color?: string | null): AgentLook {
  const i = Number.isFinite(position) && position > 0 ? Math.floor(position) : 0;
  return { shape: SHAPES[i % SHAPES.length], tone: pickedTone(color) ?? (((i % TONES) + 1) as AgentTone) };
}

/** The CSS colour of a tone; it follows the theme. */
export const toneColor = (tone: AgentTone) => `var(--ros-agent-${tone})`;
