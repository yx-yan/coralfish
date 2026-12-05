import { type ReactNode, useId, useState } from "react";
import { cn } from "@/lib/utils";

/** Level-2 status: a small card shown while the pointer or keyboard focus is on the trigger. It holds
 * no controls (role="tooltip"); Escape hides it. */
export function Peek({
  content,
  children,
  side = "right",
  className,
}: {
  content: ReactNode;
  children: ReactNode;
  side?: "right" | "bottom";
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div
      className="relative"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      aria-describedby={open ? id : undefined}
    >
      {children}
      {open && (
        <div
          id={id}
          role="tooltip"
          className={cn(
            "ros-in absolute z-40 w-68 rounded-2xl border border-ros-line bg-ros-card p-4 text-ros-ink shadow-ros [animation-duration:.2s]",
            side === "right" ? "top-[-6px] left-[calc(100%+10px)]" : "top-[calc(100%+8px)] left-0",
            className,
          )}
        >
          {content}
        </div>
      )}
    </div>
  );
}
