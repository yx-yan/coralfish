import { engineLabel } from "@/components/agent";
import type { Agent, Mode } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ChevronDownIcon } from "@/ui/icons";
import { Popover } from "@/ui/Popover";
import { CliChoice, ModelChoice, ReadyDot } from "./engine";
import { useCliReady, usePatchAgent } from "./hooks";

/** Switch an agent's CLI and model in place (docs/redesign-v2.md 4, "Agents"). Each choice is saved
 * at once; the next call uses it. The line itself says what answers now in the project's mode. */
export function ModelSwitcher({
  pid,
  agent,
  mode,
  className,
  panelClassName,
}: {
  pid: string;
  agent: Agent;
  mode: Mode | undefined;
  className?: string;
  panelClassName?: string;
}) {
  const patch = usePatchAgent(pid);
  const ready = useCliReady()[agent.cli];
  const save = (body: Partial<Agent>) => patch.mutate({ id: agent.id, body });
  return (
    <Popover
      label={`Model for ${agent.name}`}
      className={className}
      panelClassName={panelClassName}
      trigger={
        <>
          {mode === "subscription" && ready && !ready.ready && <ReadyDot ready={false} className="mr-0.5" />}
          <span className="truncate" data-testid="engine-label">
            {engineLabel(agent, mode)}
          </span>
          <ChevronDownIcon size={12} className="shrink-0" />
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {mode !== "subscription" && (
          <p className="text-[12.5px] text-ros-muted">Used in Subscription mode.</p>
        )}
        <div className="flex flex-col gap-2">
          <span className="text-[12.5px] text-ros-muted">Runs on</span>
          <CliChoice
            compact
            value={agent.cli}
            onChange={(cli) => cli !== agent.cli && save({ cli, cli_model: null })}
          />
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-[12.5px] text-ros-muted">Model</span>
          <ModelChoice
            key={agent.cli}
            cli={agent.cli}
            value={agent.cli_model}
            onChange={(cli_model) => cli_model !== agent.cli_model && save({ cli_model })}
          />
        </div>
        {patch.error && (
          <p role="alert" className={cn("text-[13px] text-[var(--ros-agent-4)]")}>
            {(patch.error as Error).message}
          </p>
        )}
      </div>
    </Popover>
  );
}
