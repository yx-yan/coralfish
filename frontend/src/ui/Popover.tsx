import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/** A small panel with controls, opened by a button. Escape (focus goes back to the button) or a click
 * outside shuts it. Unlike Peek it holds controls, so it opens on click only. */
export function Popover({
  trigger,
  label,
  children,
  className,
  panelClassName,
}: {
  /** The button's content. */
  trigger: ReactNode;
  /** Accessible name of the button and the panel. */
  label: string;
  children: ReactNode;
  className?: string;
  panelClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  const close = () => {
    setOpen(false);
    button.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [open]);

  return (
    <div
      ref={root}
      className={cn("relative", className)}
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          e.stopPropagation();
          close();
        }
      }}
    >
      <button
        ref={button}
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
        className="flex max-w-full min-w-0 items-center gap-1 rounded-md text-left hover:text-ros-ink"
      >
        {trigger}
      </button>
      {open && (
        <div
          id={id}
          role="dialog"
          aria-label={label}
          className={cn(
            "ros-in absolute top-[calc(100%+8px)] left-0 z-40 w-80 rounded-2xl border border-ros-line bg-ros-card p-4 font-ui text-ros-ink shadow-ros [animation-duration:.2s]",
            panelClassName,
          )}
        >
          {children}
        </div>
      )}
    </div>
  );
}
