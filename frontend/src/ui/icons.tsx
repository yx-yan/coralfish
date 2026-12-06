/* eslint-disable react-refresh/only-export-components */
/** Compact stroke icons (decorative: pair them with text or an aria-label). */
import type { ReactNode, SVGProps } from "react";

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
const S = (d: string, extra?: ReactNode) => (p: P) => {
  const { size = 16, ...rest } = p;
  return (
    <svg width={size} height={size} {...base} {...rest}>
      {d && <path d={d} />}
      {extra}
    </svg>
  );
};

export const SunIcon = S(
  "M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
  <circle cx="12" cy="12" r="4" />,
);
export const MoonIcon = S("M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z");
export const FolderIcon = S("M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z");
export const FolderOpenIcon = S(
  "M3 7a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v1M3 7v10a2 2 0 0 0 2 2h12l3.5-7.5A1 1 0 0 0 19.6 10H8.3a1 1 0 0 0-.9.6L3 19",
);
export const BranchIcon = S(
  "M6 8.5v7M18 10.5c0 4-6 3-11.5 5.5",
  <>
    <circle cx="6" cy="6" r="2.5" />
    <circle cx="6" cy="18" r="2.5" />
    <circle cx="18" cy="8" r="2.5" />
  </>,
);
export const ChevronDownIcon = S("M8 10l4 4 4-4");
export const ChevronRight = S("M10 8l4 4-4 4");
export const ArrowUpIcon = S("M12 19V5M5 12l7-7 7 7");
export const PlusIcon = S("M12 5v14M5 12h14");
export const PencilIcon = S("M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z");
export const SettingsIcon = S(
  "M4 7h10M18 7h2M4 17h4M12 17h8",
  <>
    <circle cx="16" cy="7" r="2" />
    <circle cx="10" cy="17" r="2" />
  </>,
);
export const CloseIcon = S("M6 6l12 12M18 6L6 18");
export const Check = S("M5 13l4 4L19 7");
export const CheckCircle2 = S("M9 12l2 2 4-4", <circle cx="12" cy="12" r="9" />);
export const CircleSlash = S("M6 18L18 6", <circle cx="12" cy="12" r="9" />);
export const ClipboardCopy = S(
  "M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M9 5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v0a2 2 0 0 1-2 2h-2a2 2 0 0 1-2-2z",
);
export const Download = S("M12 3v12M7 10l5 5 5-5M5 20h14");
export const Upload = S("M12 15V3M7 8l5-5 5 5M5 20h14");
export const File = S("M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5");
export const FileText = S(
  "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h4",
);
export const Trash2 = S("M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3");
export const RefreshCw = S("M20 11a8 8 0 0 0-14-4.5L3 9M3 4v5h5M4 13a8 8 0 0 0 14 4.5L21 15M21 20v-5h-5");
export const ShieldAlert = S("M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6zM12 9v4M12 16h.01");
export const MessageSquareWarning = S(
  "M5 5h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H9l-4 3V7a2 2 0 0 1 2-2zM12 9v3M12 15h.01",
);
export const Folder = FolderIcon;
export const Plus = PlusIcon;
export const X = CloseIcon;
