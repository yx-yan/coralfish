import type { ButtonHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

/** A small rounded choice: quick replies, model names, filters. `selected` sets aria-pressed. */
export function Chip({
  selected,
  className,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { selected?: boolean }) {
  return (
    <button
      type={type}
      aria-pressed={selected}
      className={cn(
        "inline-flex h-9 items-center gap-1.5 rounded-full border px-3.5 text-[13px] transition-colors",
        selected
          ? "border-ros-ink bg-ros-ink text-ros-bg"
          : "border-ros-line bg-transparent text-ros-ink hover:bg-ros-hover",
        className,
      )}
      {...props}
    />
  );
}
