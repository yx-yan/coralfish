import { useState } from "react";
import { ActivityPage } from "@/pages/Activity";
import { DashboardPage } from "@/pages/Dashboard";
import { MemoryPage } from "@/pages/Memory";
import { TasksPage } from "@/pages/Tasks";
import { SettingsSections } from "@/pages/Settings";
import { cn } from "@/lib/utils";
import { Button } from "@/ui/Button";
import { CloseIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";

/** Project settings (docs/redesign-v2.md 4): everything that used to be its own page, one tab each.
 * The tabs reuse the classic panels as they are ("moved, not redesigned"). */
const TABS = [
  {
    id: "general",
    label: "General",
    body: () => <SettingsSections only={["project", "mode", "providers", "security"]} />,
  },
  { id: "engines", label: "Engines", body: () => <SettingsSections only={["gateway"]} /> },
  { id: "permissions", label: "Permissions", body: () => <SettingsSections only={["permissions"]} /> },
  { id: "repository", label: "Repository", body: () => <SettingsSections only={["repo"]} /> },
  { id: "limits", label: "Limits", body: () => <SettingsSections only={["limits"]} /> },
  { id: "usage", label: "Usage & workflows", body: () => <DashboardPage embedded /> },
  { id: "tasks", label: "Tasks", body: () => <TasksPage embedded /> },
  { id: "memory", label: "Memory", body: () => <MemoryPage embedded /> },
  { id: "activity", label: "Activity", body: () => <ActivityPage embedded /> },
] as const;
export type SettingsTab = (typeof TABS)[number]["id"];

export function ProjectSettingsSheet({
  open,
  onClose,
  initial = "general",
}: {
  open: boolean;
  onClose: () => void;
  initial?: SettingsTab;
}) {
  const [tab, setTab] = useState<SettingsTab>(initial);
  const current = TABS.find((t) => t.id === tab) ?? TABS[0];
  return (
    <Sheet open={open} onClose={onClose} label="Project settings" className="max-w-[1040px] overflow-hidden">
      <div className="flex max-h-[84vh] min-h-[60vh] flex-col sm:flex-row">
        <nav
          aria-label="Settings sections"
          className="flex shrink-0 gap-1 overflow-x-auto border-b border-ros-line bg-ros-side p-3 sm:w-52 sm:flex-col sm:border-r sm:border-b-0 sm:p-4"
        >
          <div className="mb-3 hidden px-2 font-display text-[22px] sm:block">Settings</div>
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              aria-current={t.id === tab ? "page" : undefined}
              onClick={() => setTab(t.id)}
              className={cn(
                "min-h-10 shrink-0 rounded-lg px-3 text-left text-sm whitespace-nowrap transition-colors hover:bg-ros-hover",
                t.id === tab ? "bg-ros-hover font-medium text-ros-ink" : "text-ros-muted",
              )}
            >
              {t.label}
            </button>
          ))}
        </nav>
        <section aria-label={current.label} className="relative min-w-0 flex-1 overflow-y-auto p-5 sm:p-7">
          <Button
            variant="ghost"
            size="icon"
            className="absolute top-2 right-2"
            aria-label="Close"
            onClick={onClose}
          >
            <CloseIcon />
          </Button>
          <h2 className="mb-5 pr-12 font-display text-[24px]">{current.label}</h2>
          {current.body()}
        </section>
      </div>
    </Sheet>
  );
}
