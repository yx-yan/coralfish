import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { useGateway } from "@/lib/queries";
import type { GatewayAdapter, GatewayStatus } from "@/lib/types";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { ErrorNote, Section } from "./ui/page";

const when = (s: number | null | undefined) => (s ? new Date(s * 1000).toLocaleString() : "Unknown");

function Quota({ a }: { a: GatewayAdapter }) {
  const q = a.quota;
  if (!q) return <span className="text-zinc-500">Plan usage: Unknown (this CLI has not reported it)</span>;
  const wins = Object.entries(q.windows);
  return (
    <span className="text-zinc-600 dark:text-zinc-400">
      Plan usage:{" "}
      {wins.length
        ? wins
            .map(
              ([k, w]) =>
                `${k.replace("_", " ")} ${w.utilization == null ? "Unknown" : `${Math.round(w.utilization * 100)}%`}`,
            )
            .join(" · ")
        : "Unknown"}
      {q.status === "rejected" && ` · limit reached, resets ${when(q.resets_at)}`} · extra usage:{" "}
      {q.overage_status ?? "Unknown"}
      {q.using_overage ? " (IN USE)" : ""}
    </span>
  );
}

function AdapterRow({ a }: { a: GatewayAdapter }) {
  const qc = useQueryClient();
  const set = (d: GatewayStatus["adapters"]) =>
    qc.setQueryData<GatewayStatus>(["gateway"], (old) => (old ? { ...old, adapters: d } : old));
  const probe = useMutation({
    mutationFn: () => api.post<{ adapters: GatewayAdapter[] }>(`/api/gateway/${a.id}/probe`),
    onSuccess: (r) => set(r.adapters),
  });
  const ack = useMutation({
    mutationFn: (v: boolean) =>
      api.post<{ adapters: GatewayAdapter[] }>(`/api/gateway/${a.id}/extra-usage`, { acknowledged: v }),
    onSuccess: (r) => set(r.adapters),
  });
  const canProbe = a.installed && a.compliance.verdict === "allowed" && a.auth.billing === "subscription";
  return (
    <li className="space-y-1.5 px-4 py-3 text-xs" data-testid={`gateway-${a.id}`}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">{a.label}</span>
        <Badge tone={a.enabled ? "emerald" : "zinc"}>{a.enabled ? "Enabled" : "Disabled"}</Badge>
        {a.version && <span className="text-xs text-zinc-500">{a.version}</span>}
      </div>
      {!a.enabled && a.reason && <p className="text-amber-700 dark:text-amber-400">{a.reason}</p>}
      <p className="text-zinc-600 dark:text-zinc-400">
        Installed: {a.installed ? "yes" : "no"} · Sign-in:{" "}
        {a.auth.logged_in == null ? "Unknown" : a.auth.logged_in ? (a.auth.method ?? "yes") : "no"} · Billing
        route: {a.auth.billing === "unknown" ? "Unknown" : a.auth.billing}
      </p>
      <p>
        <Quota a={a} />
      </p>
      <p className="text-zinc-600 dark:text-zinc-400">
        Authorization ({a.compliance.checked_on}):{" "}
        <Badge tone={a.compliance.verdict === "allowed" ? "emerald" : "amber"}>{a.compliance.verdict}</Badge>{" "}
        {a.compliance.sources.map((s) => (
          <a key={s} href={s} target="_blank" rel="noreferrer" className="mr-2 underline">
            source
          </a>
        ))}
      </p>
      <p className="text-zinc-500">
        Verification probe:{" "}
        {a.probe
          ? `${a.probe.ok ? "passed" : "failed"} ${when(a.probe.at)} – ${a.probe.detail}`
          : "never run"}
      </p>
      <div className="flex flex-wrap items-center gap-3 pt-1">
        {canProbe && (
          <Button
            size="sm"
            disabled={probe.isPending}
            onClick={() =>
              confirm(`Run one real minimal call through ${a.label}? It uses a little of your plan.`) &&
              probe.mutate()
            }
          >
            {probe.isPending ? "Running…" : "Run verification probe"}
          </Button>
        )}
        {a.installed && a.compliance.verdict === "allowed" && !(a.quota?.overage_status === "rejected") && (
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={a.extra_usage_acknowledged}
              onChange={(e) => ack.mutate(e.target.checked)}
            />
            I checked my plan: extra (paid) usage is off, or I accept that it is on. ResearchOS still stops as
            soon as extra usage is in use.
          </label>
        )}
      </div>
      <ErrorNote error={probe.error ?? ack.error} />
    </li>
  );
}

export function GatewayPanel() {
  const qc = useQueryClient();
  const { data, isFetching } = useGateway();
  const refresh = useMutation({
    mutationFn: () => api.get<GatewayStatus>("/api/gateway?refresh=true"),
    onSuccess: (d) => qc.setQueryData(["gateway"], d),
  });
  return (
    <Section
      title="Agent Gateway (subscription CLIs)"
      actions={
        <Button size="sm" variant="ghost" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
          <RefreshCw className={isFetching || refresh.isPending ? "h-3 w-3 animate-spin" : "h-3 w-3"} />{" "}
          Re-detect
        </Button>
      }
    >
      {!data ? (
        <p className="p-4 text-xs text-zinc-500">Detecting installed CLIs…</p>
      ) : (
        <>
          <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
            {data.adapters.map((a) => (
              <AdapterRow key={a.id} a={a} />
            ))}
          </ul>
          <p className="border-t border-zinc-200 px-4 py-2 text-xs text-zinc-500 dark:border-zinc-800">
            Sign in with each vendor's own CLI (<code>claude</code>, <code>codex login</code>,{" "}
            <code>gemini</code>). ResearchOS never reads, stores or forwards credentials. Deployment:{" "}
            {data.deployment}. Running CLI processes: {data.sessions.active.length}.
          </p>
        </>
      )}
    </Section>
  );
}
