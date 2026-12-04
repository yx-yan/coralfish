import { useEffect, useMemo, useRef } from "react";
import { Composer } from "@/components/Composer";
import { MessageItem } from "@/components/MessageItem";
import { RightRail } from "@/components/RightRail";
import { WorkflowBar } from "@/components/WorkflowBar";
import { useAgentMap, usePid } from "@/lib/project";
import { useMessages, useTasks, useWorkflows } from "@/lib/queries";

export function ChatPage() {
  const pid = usePid();
  const { data: messages } = useMessages(pid);
  const { data: workflows } = useWorkflows(pid);
  const { data: tasks } = useTasks(pid);
  const agents = useAgentMap(pid);
  const taskKey = useMemo(() => Object.fromEntries((tasks ?? []).map((t) => [t.id, t.key])), [tasks]);
  const latest = workflows?.[0];
  const scroller = useRef<HTMLDivElement>(null);
  const last = messages?.at(-1);

  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 240;
    if (nearBottom || last?.author_type === "user") el.scrollTop = el.scrollHeight;
  }, [last?.id, last?.content.length, last?.author_type]);

  return (
    <div className="flex h-full">
      <div className="flex min-w-0 flex-1 flex-col">
        {latest && <WorkflowBar pid={pid} wf={latest} />}
        <div ref={scroller} className="flex-1 overflow-y-auto py-2" data-testid="chat-log" aria-live="polite">
          {messages?.length === 0 && (
            <div className="mx-auto max-w-lg px-6 py-16 text-center">
              <h2 className="text-lg font-semibold tracking-tight">
                Multiple minds. One mission. Human in control.
              </h2>
              <p className="mt-2 text-sm text-zinc-500">
                Give the team a goal. The Research Manager breaks it into tasks, the specialists work and
                review each other, and anything important waits for your approval.
              </p>
            </div>
          )}
          {messages?.map((m) => (
            <MessageItem
              key={m.id}
              m={m}
              pid={pid}
              agent={m.agent_id ? agents[m.agent_id] : undefined}
              taskKey={m.task_id ? taskKey[m.task_id] : undefined}
            />
          ))}
        </div>
        <Composer pid={pid} />
      </div>
      <RightRail pid={pid} />
    </div>
  );
}
