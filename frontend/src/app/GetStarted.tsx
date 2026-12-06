import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { GatewayPanel } from "@/components/GatewayPanel";
import { api } from "@/lib/api";
import { useGateway } from "@/lib/queries";
import type { GatewayStatus, Project } from "@/lib/types";
import { Button } from "@/ui/Button";
import { CloseIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";
import { offered, type SetupStep, setupStep } from "./onboarding";

const HIDDEN_KEY = "coralfish.getStarted";

function Copy({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        await navigator.clipboard?.writeText(text);
        setDone(true);
        setTimeout(() => setDone(false), 1200);
      }}
      className="rounded-md bg-ros-soft px-2 py-0.5 font-code text-[12.5px] hover:bg-ros-hover"
      title="Copy"
    >
      {done ? "Copied" : text}
    </button>
  );
}

function Step({ step, onVerify }: { step: SetupStep; onVerify: () => void }) {
  if (step.state === "ready") return <span className="font-medium text-[var(--ros-agent-2)]">Ready</span>;
  if (step.state === "install")
    return (
      <span className="flex flex-wrap items-center gap-2 text-ros-muted">
        {step.command ? (
          <>
            Install: <Copy text={step.command} />
          </>
        ) : (
          <a href={step.link} target="_blank" rel="noreferrer" className="underline underline-offset-4">
            Install it
          </a>
        )}
      </span>
    );
  if (step.state === "sign_in" || step.state === "api_key")
    return (
      <span className="flex flex-wrap items-center gap-2 text-ros-muted">
        {step.text}: <Copy text={step.command} />
      </span>
    );
  return (
    <span className="flex min-w-0 items-center gap-2 text-ros-muted">
      <span className="truncate" title={step.detail}>
        {step.text}
      </span>
      <Button size="sm" variant="quiet" onClick={onVerify}>
        Verify
      </Button>
    </span>
  );
}

/** Engines (the Agent Gateway panel) from the Projects page: probe and confirm without opening a project. */
export function EnginesSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Sheet open={open} onClose={onClose} label="Engines" title="Engines" className="max-w-[760px]">
      <div className="max-h-[70vh] overflow-y-auto px-6 pb-6">
        <GatewayPanel />
      </div>
    </Sheet>
  );
}

/** First-run guide on the Projects page: each subscription CLI's next step, then the demo. */
export function GetStarted({
  projects,
  onEngines,
}: {
  projects: Project[] | undefined;
  onEngines: () => void;
}) {
  const [hidden, setHidden] = useState(() => localStorage.getItem(HIDDEN_KEY) === "hidden");
  const { data } = useGateway(!hidden);
  const qc = useQueryClient();
  const recheck = useMutation({
    mutationFn: () => api.get<GatewayStatus>("/api/gateway?refresh=true"),
    onSuccess: (d) => qc.setQueryData(["gateway"], d),
  });
  if (hidden || !data || data.deployment !== "personal") return null;
  const clis = offered(data.adapters);
  const ready = clis.filter((a) => a.enabled).length;
  const demo = projects?.find((p) => p.mode === "mock");
  return (
    <section
      aria-label="Get started"
      data-testid="get-started"
      className="ros-in mt-8 rounded-[22px] bg-ros-card p-6 shadow-ros"
    >
      <div className="flex items-start gap-3">
        <div>
          <h2 className="font-display text-[22px] leading-tight font-normal">
            {ready ? "Your agents can run on your subscriptions" : "Run agents on your own subscriptions"}
          </h2>
          <p className="mt-1 text-[13.5px] text-ros-muted">
            Coralfish calls the official CLIs under your own login, never a paid API. Set up any one of them.
          </p>
        </div>
        <Button
          variant="ghost"
          size="icon"
          className="-mt-2 -mr-2 ml-auto"
          aria-label="Hide Get started"
          onClick={() => {
            localStorage.setItem(HIDDEN_KEY, "hidden");
            setHidden(true);
          }}
        >
          <CloseIcon />
        </Button>
      </div>
      <ul className="mt-4 divide-y divide-ros-line">
        {clis.map((a) => (
          <li
            key={a.id}
            data-testid={`setup-${a.id}`}
            className="flex items-center gap-4 py-2.5 text-[13.5px]"
          >
            <span className="w-48 shrink-0 font-medium">{a.label}</span>
            <Step step={setupStep(a)} onVerify={onEngines} />
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap items-center gap-2 text-[13px] text-ros-muted">
        <Button size="sm" variant="quiet" disabled={recheck.isPending} onClick={() => recheck.mutate()}>
          {recheck.isPending ? "Checking…" : "Check again"}
        </Button>
        <Button size="sm" variant="ghost" onClick={onEngines}>
          Engine details
        </Button>
        <span className="ml-auto">
          {ready
            ? "New projects can now run on them: choose “Your subscriptions” when you create one."
            : demo && (
                <>
                  Nothing to install for a first look:{" "}
                  <Link to={`/p/${demo.id}`} className="text-ros-ink underline underline-offset-4">
                    open {demo.name}
                  </Link>{" "}
                  (simulated, offline).
                </>
              )}
        </span>
      </div>
    </section>
  );
}
