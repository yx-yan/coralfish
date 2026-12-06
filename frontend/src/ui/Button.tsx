import type { ButtonHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

const variants = {
  primary: "bg-ros-ink text-ros-bg hover:opacity-90",
  quiet: "border border-ros-line bg-transparent text-ros-ink hover:bg-ros-hover",
  ghost: "bg-transparent text-ros-muted hover:bg-ros-hover hover:text-ros-ink",
};
const sizes = {
  md: "h-11 rounded-xl px-4 text-sm gap-2",
  sm: "h-9 rounded-lg px-3 text-[13px] gap-1.5",
  icon: "h-11 w-11 rounded-xl justify-center",
};
export type ButtonVariant = keyof typeof variants;
export type ButtonSize = keyof typeof sizes;

export function Button({
  variant = "quiet",
  size = "md",
  className,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: ButtonSize }) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex shrink-0 items-center font-medium transition-[opacity,background-color,transform] active:scale-[.97]",
        "disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        sizes[size],
        className,
      )}
      {...props}
    />
  );
}
