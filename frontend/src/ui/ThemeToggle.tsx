import { useTheme } from "@/theme/useTheme";
import { Button } from "./Button";
import { MoonIcon, SunIcon } from "./icons";

export function ThemeToggle({ className }: { className?: string }) {
  const { dark, toggle } = useTheme();
  return (
    <Button
      variant="quiet"
      size="icon"
      onClick={toggle}
      aria-label={dark ? "Light theme" : "Dark theme"}
      className={className}
    >
      {dark ? <SunIcon /> : <MoonIcon />}
    </Button>
  );
}
