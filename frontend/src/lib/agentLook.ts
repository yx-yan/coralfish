/** How an agent looks in v2 (docs/redesign-v2.md, "Agent identity"): a shape and one of six colour
 * tones, both chosen by the agent's position in the team. */
export type AgentShape = "circle" | "triangle" | "half" | "square" | "diamond";
export type AgentTone = 1 | 2 | 3 | 4 | 5 | 6;
export type AgentLook = { shape: AgentShape; tone: AgentTone };

const SHAPES: AgentShape[] = ["circle", "triangle", "half", "square", "diamond"];
export const TONES = 6;

export function agentLook(position: number): AgentLook {
  const i = Number.isFinite(position) && position > 0 ? Math.floor(position) : 0;
  return { shape: SHAPES[i % SHAPES.length], tone: ((i % TONES) + 1) as AgentTone };
}

/** The CSS colour of a tone; it follows the theme. */
export const toneColor = (tone: AgentTone) => `var(--ros-agent-${tone})`;
