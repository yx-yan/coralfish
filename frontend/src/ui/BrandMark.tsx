/** The ResearchOS mark: four agent pieces. */
export function BrandMark({ size = 22 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      <circle cx="8" cy="8" r="5" style={{ fill: "var(--ros-agent-1)" }} />
      <rect x="13" y="3" width="9" height="9" rx="2" style={{ fill: "var(--ros-agent-4)" }} />
      <path d="M8 14l5 8H3z" style={{ fill: "var(--ros-agent-2)" }} />
      <path d="M17.5 13l4.5 4.5-4.5 4.5-4.5-4.5z" style={{ fill: "var(--ros-agent-5)" }} />
    </svg>
  );
}
