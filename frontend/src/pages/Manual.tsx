import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, ClipboardCopy } from "lucide-react";
import { useState } from "react";
import { AgentAvatar } from "@/components/agent";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";
import { Empty, ErrorNote, PageHeader, Section } from "@/components/ui/page";
import { api, p } from "@/lib/api";
import { usePid } from "@/lib/project";
import { useAgents, useManual } from "@/lib/queries";
import type { Agent, ManualRequest } from "@/lib/types";
import { humanize } from "@/lib/utils";

function PendingCard({ pid, req, agent }: { pid: string; req: ManualRequest; agent?: Agent }) {
  const qc = useQueryClient();
  const [reply, setReply] = useState("");
  const [copied, setCopied] = useState(false);
  const submit = useMutation({
    mutationFn: () => api.post<ManualRequest>(p(pid, `/manual/${req.id}/reply`), { reply }),
    onSuccess: () => {
      setReply("");
      qc.invalidateQueries({ queryKey: ["manual", pid] });
      qc.invalidateQueries({ queryKey: ["workflows", pid] });
    },
  });
  const copy = async () => {
    await navigator.clipboard.writeText(req.prompt);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <Section
      title={`${agent ? `@${agent.handle}` : "Agent"} · ${humanize(req.purpose)}`}
      actions={<Badge tone="amber">Waiting for you</Badge>}
    >
      <div className="space-y-3 p-4 text-sm" data-testid="manual-request">
        <div className="flex items-center gap-2">
          {agent && <AgentAvatar agent={agent} />}
          <p className="text-xs text-zinc-500">
            1. Copy the prompt into a new chat in <span className="font-medium">{req.target}</span>. 2. Paste
            the whole answer below. The workflow continues automatically.
          </p>
        </div>
        {req.reason && <p className="text-xs text-zinc-500">Why manual: {req.reason}</p>}
        <details className="rounded-md border border-zinc-200 dark:border-zinc-800">
          <summary className="cursor-pointer px-3 py-1.5 text-xs text-zinc-500">
            Show prompt ({req.prompt.length.toLocaleString()} characters)
          </summary>
          <pre className="max-h-72 overflow-auto px-3 py-2 text-xs whitespace-pre-wrap">{req.prompt}</pre>
        </details>
        <Button size="sm" onClick={copy}>
          {copied ? <Check className="h-3.5 w-3.5" /> : <ClipboardCopy className="h-3.5 w-3.5" />}
          {copied ? "Copied" : "Copy prompt"}
        </Button>
        <Textarea
          rows={8}
          value={reply}
          onChange={(e) => setReply(e.target.value)}
          placeholder="Paste the full answer here, including the final ```json block."
          aria-label="Reply"
        />
        <ErrorNote error={submit.error} />
        <Button
          variant="primary"
          disabled={!reply.trim() || submit.isPending}
          onClick={() => submit.mutate()}
        >
          Import reply
        </Button>
      </div>
    </Section>
  );
}

/** `embedded`: inside the studio's Manual Chat sheet, without the page header; `agentId` keeps one
 * agent's requests (opened from that agent's thread). */
export function ManualPage({ embedded = false, agentId }: { embedded?: boolean; agentId?: string }) {
  const pid = usePid();
  const { data: all } = useManual(pid);
  const { data: agents } = useAgents(pid);
  const byId = new Map(agents?.map((a) => [a.id, a]));
  const requests = agentId ? all?.filter((r) => r.agent_id === agentId) : all;
  const pending = requests?.filter((r) => r.status === "pending") ?? [];
  const history = requests?.filter((r) => r.status !== "pending") ?? [];
  return (
    <div className={embedded ? "" : "h-full overflow-y-auto"}>
      {!embedded && (
        <PageHeader
          title="Manual inbox"
          description="Manual Chat: relay prompts through the official ChatGPT, Claude or Gemini web apps yourself. No API, no browser automation, no extra cost."
        />
      )}
      <div className={embedded ? "space-y-4" : "mx-auto max-w-3xl space-y-4 p-4 sm:p-6"}>
        {pending.length === 0 && <Empty>Nothing is waiting for you.</Empty>}
        {pending.map((r) => (
          <PendingCard key={r.id} pid={pid} req={r} agent={r.agent_id ? byId.get(r.agent_id) : undefined} />
        ))}
        {history.length > 0 && (
          <Section title="History">
            <ul className="divide-y divide-zinc-200 text-xs dark:divide-zinc-800">
              {history.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-2 px-4 py-2">
                  <span className="font-medium">
                    @{(r.agent_id && byId.get(r.agent_id)?.handle) || "agent"} · {humanize(r.purpose)}
                  </span>
                  <Badge tone={r.status === "consumed" ? "emerald" : r.status === "invalid" ? "red" : "zinc"}>
                    {r.status === "consumed" ? "Used" : humanize(r.status)}
                  </Badge>
                  {r.error && <span className="text-red-600">{r.error}</span>}
                </li>
              ))}
            </ul>
          </Section>
        )}
      </div>
    </div>
  );
}
