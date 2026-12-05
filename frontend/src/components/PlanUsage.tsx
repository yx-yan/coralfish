import { CLI_LABEL } from "@/components/agent";
import { Badge, type Tone } from "@/components/ui/badge";
import { Section } from "@/components/ui/page";
import { useGateway } from "@/lib/queries";
import type { Agent, GatewayAdapter, QuotaWindow } from "@/lib/types";
import { cn, humanize, timeAgo } from "@/lib/utils";

const WINDOW_LABEL: Record<string, string> = {
  five_hour: "5-hour window",
  seven_day: "Weekly",
  seven_day_opus: "Weekly (Opus)",
  seven_day_sonnet: "Weekly (Sonnet)",
};

function when(s: number | null) {
  if (!s) return null;
  const ms = s * 1000 - Date.now();
  if (ms <= 0) return "resets now";
  const h = Math.floor(ms / 3_600_000);
  return h >= 24
    ? `resets in ${Math.round(h / 24)} d`
    : h >= 1
      ? `resets in ${h} h`
      : `resets in ${Math.ceil(ms / 60_000)} min`;
}

export function Meter({ name, w }: { name: string; w: QuotaWindow }) {
  const pct = w.utilization == null ? null : Math.round(w.utilization * 100);
  const color = pct == null ? "" : pct >= 90 ? "bg-red-500" : pct >= 70 ? "bg-amber-500" : "bg-emerald-500";
  return (
    <div className="text-xs" data-testid="plan-meter">
      <div className="flex justify-between gap-2">
        <span className="text-zinc-600 dark:text-zinc-400">{WINDOW_LABEL[name] ?? humanize(name)}</span>
        <span className="tabular-nums">
          {pct == null ? <span className="text-zinc-400">Unknown</span> : `${pct}%`}
          {w.resets_at && <span className="ml-1 text-zinc-400">· {when(w.resets_at)}</span>}
        </span>
      </div>
      <div
        className="mt-1 h-1.5 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800"
        role="meter"
        aria-label={`${WINDOW_LABEL[name] ?? name} used`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct ?? undefined}
      >
        {pct != null && (
          <div className={cn("h-full rounded-full", color)} style={{ width: `${Math.min(100, pct)}%` }} />
        )}
      </div>
    </div>
  );
}

function extraUsage(q: NonNullable<GatewayAdapter["quota"]>): { label: string; tone: Tone } {
  if (q.using_overage) return { label: "Extra usage IN USE", tone: "red" };
  if (q.overage_status === "rejected" || q.overage_status === "disabled")
    return { label: "Extra usage off", tone: "emerald" };
  if (q.overage_status) return { label: `Extra usage ${q.overage_status}`, tone: "amber" };
  return { label: "Extra usage unknown", tone: "zinc" };
}

function AdapterUsage({ a }: { a: GatewayAdapter }) {
  const q = a.quota;
  const windows = q ? Object.entries(q.windows) : [];
  const extra = q ? extraUsage(q) : null;
  return (
    <div className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">{CLI_LABEL[a.id] ?? a.label}</span>
        {!a.enabled && <Badge tone="zinc">Not enabled</Badge>}
        {q?.status === "rejected" && <Badge tone="red">Plan limit reached</Badge>}
        {extra && <Badge tone={extra.tone}>{extra.label}</Badge>}
        {q?.recorded_at && (
          <span className="ml-auto text-[11px] text-zinc-400">
            updated {timeAgo(new Date(q.recorded_at * 1000).toISOString())}
          </span>
        )}
      </div>
      {windows.length ? (
        windows.map(([k, w]) => <Meter key={k} name={k} w={w} />)
      ) : (
        <p className="text-xs text-zinc-500">
          Plan usage: Unknown. This CLI has not reported it{q ? "" : " yet (it reports after its first call)"}
          .
        </p>
      )}
    </div>
  );
}

/** Plan usage of the subscription CLIs this project's agents use, as the CLIs themselves report it. */
export function PlanUsage({ agents }: { agents: Agent[] }) {
  const { data } = useGateway();
  const used = new Set(agents.filter((a) => a.enabled).map((a) => a.cli));
  if (!data) {
    // The first status check asks each CLI for its login, which can take a few seconds.
    return used.size > 0 && !(used.size === 1 && used.has("manual")) ? (
      <Section title="Plan usage">
        <p className="px-4 py-3 text-xs text-zinc-500">Checking the CLIs…</p>
      </Section>
    ) : null;
  }
  const adapters = data.adapters.filter((a) => used.has(a.id));
  if (!adapters.length) return null;
  return (
    <Section title="Plan usage">
      <div className="grid divide-y divide-zinc-200 sm:grid-cols-2 sm:divide-x sm:divide-y-0 lg:grid-cols-3 dark:divide-zinc-800">
        {adapters.map((a) => (
          <AdapterUsage key={a.id} a={a} />
        ))}
      </div>
    </Section>
  );
}
