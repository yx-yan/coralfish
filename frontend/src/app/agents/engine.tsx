import { useState } from "react";
import { CLI_LABEL } from "@/components/agent";
import { useSettings } from "@/lib/queries";
import type { CliId } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Chip } from "@/ui/Chip";
import { useCliReady } from "./hooks";

export function ReadyDot({ ready, className }: { ready: boolean | undefined; className?: string }) {
  return (
    <span
      aria-hidden="true"
      data-ready={ready ? "yes" : "no"}
      className={cn(
        "inline-block h-2 w-2 shrink-0 rounded-full",
        ready ? "bg-[var(--ros-agent-2)]" : "bg-ros-line2",
        className,
      )}
    />
  );
}

const MODEL_ID = /^[A-Za-z0-9._:\-[\]]{1,80}$/;

/** CLI choices as a radio group: label and a ready dot (grey when the CLI cannot run now). */
export function CliChoice({
  value,
  onChange,
  compact = false,
}: {
  value: CliId;
  onChange: (cli: CliId) => void;
  compact?: boolean;
}) {
  const { data: settings } = useSettings();
  const ready = useCliReady();
  return (
    <div role="radiogroup" aria-label="Runs on" className={cn("grid gap-2", compact ? "" : "grid-cols-2")}>
      {(settings?.cli_choices ?? []).map((c) => {
        const r = ready[c];
        return (
          <button
            key={c}
            type="button"
            role="radio"
            aria-checked={value === c}
            title={r?.reason}
            onClick={() => onChange(c)}
            className={cn(
              "flex min-h-11 items-center gap-2.5 rounded-xl border-[1.5px] px-3.5 text-left text-sm transition-colors",
              value === c ? "border-ros-ink bg-ros-bg" : "border-ros-line hover:bg-ros-hover",
            )}
          >
            <ReadyDot ready={r?.ready} />
            <span className="min-w-0 flex-1 truncate">{CLI_LABEL[c]}</span>
          </button>
        );
      })}
    </div>
  );
}

/** Model chips for one CLI (the allowlist), "Default" (the CLI's own), and a free model id. */
export function ModelChoice({
  cli,
  value,
  onChange,
}: {
  cli: CliId;
  value: string | null;
  onChange: (model: string | null) => void;
}) {
  const { data: settings } = useSettings();
  const listed = settings?.cli_models[cli] ?? [];
  const isListed = value === null || listed.some((m) => m.id === value);
  const [other, setOther] = useState(isListed ? "" : (value ?? ""));
  const valid = MODEL_ID.test(other.trim());
  if (cli === "manual")
    return <p className="text-[13px] text-ros-muted">You choose the model in the web app.</p>;
  return (
    <div className="flex flex-col gap-2.5">
      <div role="radiogroup" aria-label="Model" className="flex flex-wrap gap-1.5">
        <Chip
          role="radio"
          aria-checked={value === null}
          selected={value === null}
          onClick={() => onChange(null)}
        >
          Default
        </Chip>
        {listed.map((m) => (
          <Chip
            key={m.id}
            role="radio"
            aria-checked={value === m.id}
            selected={value === m.id}
            onClick={() => onChange(m.id)}
          >
            {m.label}
          </Chip>
        ))}
      </div>
      <div className="flex gap-2">
        <input
          aria-label="Other model id"
          value={other}
          onChange={(e) => setOther(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              if (valid) onChange(other.trim());
            }
          }}
          placeholder="Other model id"
          maxLength={80}
          className={cn(
            "h-9 min-w-0 flex-1 rounded-lg border bg-ros-bg px-3 font-code text-[12.5px] outline-none focus:border-ros-line2",
            !isListed ? "border-ros-ink" : "border-ros-line",
          )}
        />
        <button
          type="button"
          disabled={!valid || other.trim() === value}
          onClick={() => onChange(other.trim())}
          className="h-9 rounded-lg border border-ros-line px-3 text-[13px] hover:bg-ros-hover disabled:opacity-50"
        >
          Use
        </button>
      </div>
    </div>
  );
}
