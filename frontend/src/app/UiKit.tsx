import { useState } from "react";
import type { AgentTone } from "@/lib/agentLook";
import { agentLook } from "@/lib/agentLook";
import { AgentMark, type MarkStatus } from "@/ui/AgentMark";
import { Button, ButtonLink } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Chip } from "@/ui/Chip";
import { ArrowUpIcon, CloseIcon } from "@/ui/icons";
import { Peek } from "@/ui/Peek";
import { Sheet } from "@/ui/Sheet";
import { ThemeToggle } from "@/ui/ThemeToggle";

const STATUSES: MarkStatus[] = ["idle", "working", "needs"];

/** Every v2 primitive in one place, to check both themes (docs/redesign-v2.md, step 3). */
export function UiKit() {
  const [chip, setChip] = useState("sonnet");
  const [sheet, setSheet] = useState(false);
  return (
    <div className="mx-auto max-w-5xl px-8 py-10">
      <header className="flex items-center gap-3">
        <h1 className="font-display text-4xl font-normal tracking-tight">UI kit</h1>
        <ButtonLink to="/next" variant="ghost" size="sm" className="ml-auto">
          Projects
        </ButtonLink>
        <ThemeToggle />
      </header>

      <section aria-label="Agent marks" className="mt-10 grid gap-4">
        {STATUSES.map((status) => (
          <div key={status} className="flex items-center gap-5">
            <span className="w-16 text-xs text-ros-muted">{status}</span>
            {[0, 1, 2, 3, 4, 5].map((pos) => (
              <AgentMark key={pos} {...agentLook(pos)} status={status} label={`Agent ${pos + 1}`} />
            ))}
          </div>
        ))}
        <div className="flex gap-2">
          {([1, 2, 3, 4, 5, 6] as AgentTone[]).map((t) => (
            <span
              key={t}
              className="rounded-full px-2.5 py-0.5 text-[11px] font-medium"
              style={{ background: `var(--ros-agent-${t})`, color: "var(--ros-on-agent)" }}
            >
              Agent {t}
            </span>
          ))}
        </div>
      </section>

      <section aria-label="Buttons" className="mt-10 flex flex-wrap items-center gap-3">
        <Button variant="primary">Run it</Button>
        <Button>Ask</Button>
        <Button variant="ghost">Not now</Button>
        <Button variant="primary" size="sm">
          Small
        </Button>
        <Button variant="quiet" size="icon" aria-label="Send">
          <ArrowUpIcon />
        </Button>
      </section>

      <section aria-label="Chips" className="mt-6 flex flex-wrap gap-2">
        {["default", "opus", "sonnet", "haiku"].map((m) => (
          <Chip key={m} selected={chip === m} onClick={() => setChip(m)} className="font-code text-xs">
            {m}
          </Chip>
        ))}
      </section>

      <section aria-label="Cards" className="mt-10 grid gap-6 sm:grid-cols-2">
        <Card className="p-5">
          <div className="text-xs text-ros-muted">Goal</div>
          <p className="mt-2 font-display text-[23px] leading-snug">
            How should EV aggregators coordinate to provide frequency regulation?
          </p>
        </Card>
        <Card className="p-5">
          <Peek
            side="bottom"
            content={
              <>
                <div className="font-medium">Engineer</div>
                <div className="mt-2 font-display text-[15px]">Waiting for your OK to run 3 seeds</div>
              </>
            }
          >
            <button type="button" className="flex items-center gap-3 rounded-xl p-2 hover:bg-ros-hover">
              <AgentMark {...agentLook(3)} status="needs" />
              <span>Hover or focus for a peek</span>
            </button>
          </Peek>
          <Button className="mt-4" onClick={() => setSheet(true)}>
            Open a sheet
          </Button>
        </Card>
      </section>

      <Sheet open={sheet} onClose={() => setSheet(false)} label="Example sheet" className="max-w-lg p-8">
        <div className="flex items-start">
          <h2 className="font-display text-[28px] font-normal">Example sheet</h2>
          <Button
            variant="ghost"
            size="icon"
            className="ml-auto"
            aria-label="Close"
            onClick={() => setSheet(false)}
          >
            <CloseIcon />
          </Button>
        </div>
        <label className="mt-6 block text-[12.5px] text-ros-muted" htmlFor="kit-name">
          Name
        </label>
        <input
          id="kit-name"
          className="mt-2 h-11 w-full rounded-xl border border-ros-line bg-ros-bg px-3.5 outline-none focus:border-ros-line2"
        />
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setSheet(false)}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => setSheet(false)}>
            Create
          </Button>
        </div>
      </Sheet>
    </div>
  );
}
