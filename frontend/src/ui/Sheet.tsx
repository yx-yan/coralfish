import { type ReactNode, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/utils";
import { Button } from "./Button";
import { CloseIcon } from "./icons";

/** Open sheets, newest last: Escape and Tab belong to the top one. */
const stack: object[] = [];

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])';

/** A modal panel over a scrim: Escape and the scrim close it, Tab stays inside, focus returns to
 * where it was when the sheet closes. `bottom`: slides up from the bottom edge (phones). */
export function Sheet({
  open,
  onClose,
  label,
  title,
  subtitle,
  children,
  className,
  placement = "center",
}: {
  open: boolean;
  onClose: () => void;
  label: string;
  title?: string;
  subtitle?: string;
  children: ReactNode;
  className?: string;
  placement?: "center" | "bottom";
}) {
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });

  useEffect(() => {
    if (!open) return;
    const before = document.activeElement as HTMLElement | null;
    const el = panel.current;
    const token = {};
    stack.push(token);
    (el?.querySelector<HTMLElement>(FOCUSABLE) ?? el)?.focus();
    // On the document, not the panel: a button that disappears after a click (Approve) drops focus to
    // the body, and Escape must still close the sheet. Only the top sheet reacts.
    const onKey = (e: KeyboardEvent) => {
      if (stack.at(-1) !== token || !el) return;
      if (e.key === "Escape") {
        e.stopPropagation();
        close.current();
      } else if (e.key === "Tab") {
        const items = Array.from(el.querySelectorAll<HTMLElement>(FOCUSABLE));
        if (!items.length) return e.preventDefault();
        const first = items[0];
        const last = items[items.length - 1];
        const inside = el.contains(document.activeElement);
        if (!inside || (e.shiftKey && document.activeElement === first)) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      stack.splice(stack.indexOf(token), 1);
      before?.focus?.();
    };
  }, [open]);

  if (!open) return null;
  return createPortal(
    <div
      className={cn(
        "fixed inset-0 z-50 flex justify-center",
        placement === "bottom" ? "items-end" : "items-start overflow-y-auto px-4 py-[8vh]",
      )}
    >
      <div
        className="absolute inset-0 bg-ros-scrim"
        data-testid="sheet-scrim"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        className={cn(
          "ros-in relative w-full max-w-3xl bg-ros-card font-ui text-ros-ink shadow-ros outline-none",
          placement === "bottom" ? "rounded-t-[26px]" : "rounded-[26px]",
          className,
        )}
      >
        {title !== undefined ? (
          <div className="relative max-h-[84vh] overflow-y-auto p-5 sm:p-7">
            <Button
              variant="ghost"
              size="icon"
              className="absolute top-2 right-2"
              aria-label="Close"
              onClick={onClose}
            >
              <CloseIcon />
            </Button>
            {title && <h2 className="font-display text-[24px] leading-tight font-normal">{title}</h2>}
            {subtitle && <p className="mt-1 text-[13.5px] text-ros-muted">{subtitle}</p>}
            <div className={title ? "mt-5" : "pt-7"}>{children}</div>
          </div>
        ) : (
          children
        )}
      </div>
    </div>,
    document.body,
  );
}
