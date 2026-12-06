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

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    // On the document, not the panel: a control that re-renders after a click (Use) drops focus to the
    // body, and Escape must still close the panel. Capture phase, so a popover inside a sheet closes
    // before the sheet; focus elsewhere (another control) keeps its own Escape.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const active = document.activeElement;
      if (active && active !== document.body && !root.current?.contains(active)) return;
      e.stopPropagation();
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  return (
    <div ref={root} className={cn("relative", className)}>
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
