/** Stroke icons drawn for v2 (decorative: pair them with text or an aria-label). */
import type { SVGProps } from "react";

const base = {
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};
type P = SVGProps<SVGSVGElement> & { size?: number };
const sized = ({ size = 16, ...p }: P) => ({ width: size, height: size, ...base, ...p });

export const SunIcon = (p: P) => (
  <svg {...sized(p)}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);
export const MoonIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
  </svg>
);
export const FolderIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
  </svg>
);
export const BranchIcon = (p: P) => (
  <svg {...sized(p)}>
    <circle cx="6" cy="6" r="2.5" />
    <circle cx="6" cy="18" r="2.5" />
    <circle cx="18" cy="8" r="2.5" />
    <path d="M6 8.5v7M18 10.5c0 4-6 3-11.5 5.5" />
  </svg>
);
export const ChevronDownIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M8 10l4 4 4-4" />
  </svg>
);
export const ArrowUpIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M12 19V5M5 12l7-7 7 7" />
  </svg>
);
export const PlusIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);
export const PencilIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z" />
  </svg>
);
export const SettingsIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M4 7h10M18 7h2M4 17h4M12 17h8" />
    <circle cx="16" cy="7" r="2" />
    <circle cx="10" cy="17" r="2" />
  </svg>
);
export const CloseIcon = (p: P) => (
  <svg {...sized(p)}>
    <path d="M6 6l12 12M18 6L6 18" />
  </svg>
);
