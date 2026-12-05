import {
  Bell,
  BellOff,
  GitBranch,
  Activity,
  Bot,
  Brain,
  CheckCircle2,
  ClipboardPaste,
  FolderOpen,
  KanbanSquare,
  LayoutDashboard,
  Menu,
  MessagesSquare,
  Moon,
  Settings,
  Sun,
  X,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { type DesktopAlerts, useAttention, useDesktopAlerts } from "@/lib/attention";
import { useProjectEvents } from "@/lib/events";
import { usePid, useProject } from "@/lib/project";
import { useApprovals, useManual, useProjects } from "@/lib/queries";
import type { Mode } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Select } from "./ui/field";

const NAV = [
  { to: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "chat", label: "Group Chat", icon: MessagesSquare },
  { to: "tasks", label: "Tasks", icon: KanbanSquare },
  { to: "approvals", label: "Approvals", icon: CheckCircle2 },
  { to: "manual", label: "Manual inbox", icon: ClipboardPaste },
  { to: "agents", label: "Agents", icon: Bot },
  { to: "code", label: "Code & runs", icon: GitBranch },
  { to: "files", label: "Files", icon: FolderOpen },
  { to: "memory", label: "Memory", icon: Brain },
  { to: "activity", label: "Activity", icon: Activity },
  { to: "settings", label: "Settings", icon: Settings },
];

function useTheme() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  const toggle = () => {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem("theme", next ? "dark" : "light");
    setDark(next);
  };
  return { dark, toggle };
}

function Sidebar({ onNavigate, alerts }: { onNavigate?: () => void; alerts: DesktopAlerts }) {
  const pid = usePid();
  const navigate = useNavigate();
  const location = useLocation();
  const { data: projects } = useProjects();
  const { data: approvals } = useApprovals(pid);
  const pending = approvals?.filter((a) => a.status === "pending").length ?? 0;
  const { data: manual } = useManual(pid);
  const manualPending = manual?.filter((m) => m.status === "pending").length ?? 0;
  const { dark, toggle } = useTheme();
  const section = location.pathname.split("/")[3] ?? "chat";

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 px-4 pt-4 pb-3">
        <img src="/favicon.svg" alt="" className="h-6 w-6" />
        <div className="leading-tight">
          <div className="text-sm font-semibold tracking-tight">ResearchOS</div>
          <div className="text-[10px] text-zinc-500">Human in control</div>
        </div>
      </div>
      <div className="px-3 pb-3">
        <Select
          aria-label="Project"
          value={pid}
          onChange={(e) => {
            navigate(`/p/${e.target.value}/${section}`);
            onNavigate?.();
          }}
        >
          {projects?.map((pr) => (
            <option key={pr.id} value={pr.id}>
              {pr.name}
            </option>
          ))}
        </Select>
      </div>
      <nav className="flex-1 space-y-0.5 px-2" aria-label="Main">
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={`/p/${pid}/${to}`}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors",
                isActive
                  ? "bg-zinc-200/70 font-medium text-zinc-900 dark:bg-zinc-800 dark:text-zinc-100"
                  : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-900 dark:hover:text-zinc-100",
              )
            }
          >
            <Icon className="h-4 w-4" />
            <span className="flex-1">{label}</span>
            {to === "manual" && manualPending > 0 && (
              <span
                className="rounded-full bg-amber-500 px-1.5 text-[10px] leading-4 font-semibold text-white"
                data-testid="manual-count"
              >
                {manualPending}
              </span>
            )}
            {to === "approvals" && pending > 0 && (
              <span
                className="rounded-full bg-amber-500 px-1.5 text-[10px] leading-4 font-semibold text-white"
                data-testid="pending-count"
              >
                {pending}
              </span>
            )}
          </NavLink>
        ))}
      </nav>
      <div className="flex items-center justify-between border-t border-zinc-200 px-3 py-2 dark:border-zinc-800">
        <a
          href="https://github.com/yx-yan/research-os"
          target="_blank"
          rel="noreferrer"
          className="text-[11px] text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200"
        >
          v0.1.0 · MIT
        </a>
        {alerts.supported && (
          <button
            type="button"
            onClick={alerts.toggle}
            disabled={alerts.blocked}
            className="ml-auto rounded-md p-1.5 text-zinc-500 hover:bg-zinc-100 disabled:opacity-40 dark:hover:bg-zinc-800"
            aria-label={alerts.on ? "Turn off desktop alerts" : "Turn on desktop alerts"}
            aria-pressed={alerts.on}
            title={
              alerts.blocked
                ? "Desktop alerts are blocked in this browser's site settings"
                : alerts.on
                  ? "Desktop alerts on: you are told when an approval or manual prompt waits"
                  : "Turn on desktop alerts for approvals and manual prompts"
            }
          >
            {alerts.on ? <Bell className="h-4 w-4" /> : <BellOff className="h-4 w-4" />}
          </button>
        )}
        <button
          type="button"
          onClick={toggle}
          className="rounded-md p-1.5 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"
          aria-label="Toggle dark mode"
        >
          {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </button>
      </div>
    </div>
  );
}

const BANNER: Record<Mode, { title: string; text: string; cls: string }> = {
  subscription: {
    title: "Subscription mode",
    text: "Agents run on the official CLIs you signed in to. No API key; stops instead of incurring extra charges.",
    cls: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/20 dark:bg-emerald-500/10 dark:text-emerald-300",
  },
  manual: {
    title: "Manual Chat mode",
    text: "You relay each prompt through the official web apps and import the answers (Manual inbox).",
    cls: "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-300",
  },
  mock: {
    title: "Mock mode",
    text: "Every agent reply is simulated. No model is called and no account is needed.",
    cls: "border-violet-200 bg-violet-50 text-violet-800 dark:border-violet-500/20 dark:bg-violet-500/10 dark:text-violet-300",
  },
  live: {
    title: "Paid API mode",
    text: "Optional extension: prompts go to the configured API providers and are billed per token.",
    cls: "border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-500/20 dark:bg-sky-500/10 dark:text-sky-300",
  },
  local: {
    title: "Local Model mode",
    text: "Planned (Ollama).",
    cls: "border-zinc-200 bg-zinc-50 text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300",
  },
};

function ModeBanner({ connected }: { connected: boolean }) {
  const project = useProject();
  if (!project) return null;
  const b = BANNER[project.mode] ?? BANNER.mock;
  return (
    <div
      className={cn("flex items-center gap-2 border-b px-4 py-1.5 text-xs sm:px-6", b.cls)}
      data-testid="mode-banner"
    >
      <span className="font-semibold">{b.title}</span>
      <span className="hidden truncate sm:inline">{b.text}</span>
      <span
        className="ml-auto inline-flex items-center gap-1.5"
        title={connected ? "Live updates connected" : "Reconnecting"}
      >
        <span className={cn("h-1.5 w-1.5 rounded-full", connected ? "bg-emerald-500" : "bg-zinc-400")} />
        <span className="hidden sm:inline">{connected ? "Connected" : "Reconnecting"}</span>
      </span>
    </div>
  );
}

export function Layout() {
  const pid = usePid();
  const connected = useProjectEvents(pid);
  const [open, setOpen] = useState(false);
  // Once per page (the sidebar can be mounted twice): tab title count and desktop alerts.
  const alerts = useDesktopAlerts();
  const { data: approvals } = useApprovals(pid);
  const { data: manual } = useManual(pid);
  useAttention(
    approvals?.filter((a) => a.status === "pending").length ?? 0,
    manual?.filter((m) => m.status === "pending").length ?? 0,
    alerts.on,
  );
  return (
    <div className="flex h-full">
      <aside className="hidden w-56 shrink-0 border-r border-zinc-200 bg-zinc-50/60 md:block dark:border-zinc-800 dark:bg-zinc-900/40">
        <Sidebar alerts={alerts} />
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-black/40" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 bg-white shadow-xl dark:bg-zinc-950">
            <button
              type="button"
              className="absolute top-3 right-3 p-1"
              onClick={() => setOpen(false)}
              aria-label="Close menu"
            >
              <X className="h-4 w-4" />
            </button>
            <Sidebar onNavigate={() => setOpen(false)} alerts={alerts} />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-2 border-b border-zinc-200 px-3 py-2 md:hidden dark:border-zinc-800">
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-label="Open menu"
            className="rounded-md p-1.5 hover:bg-zinc-100 dark:hover:bg-zinc-800"
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="text-sm font-semibold">ResearchOS</span>
        </div>
        <ModeBanner connected={connected} />
        <main className="min-h-0 flex-1 overflow-hidden">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
