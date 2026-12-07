import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  type FormEvent,
  type KeyboardEvent,
  lazy,
  memo,
  Suspense,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link } from "react-router";
import { ModelSwitcher } from "@/app/agents/ModelSwitcher";
import { WorkflowControls } from "@/app/WorkflowControls";
import { workflowPhrase } from "@/app/workflowPhrase";
import { Markdown } from "@/components/Markdown";
import { agentLook, toneColor } from "@/lib/agentLook";
import { api, p } from "@/lib/api";
import { useProject } from "@/lib/project";
import { useFiles, useManual, useMessages, useWorkflows } from "@/lib/queries";
import type { Agent, AgentStatus, Message, Mode } from "@/lib/types";
import { clock, cn, DEMO_GOAL } from "@/lib/utils";
import { AgentMark } from "@/ui/AgentMark";
import { Button } from "@/ui/Button";
import { Chip } from "@/ui/Chip";
import { ArrowUpIcon, CloseIcon, PlusIcon } from "@/ui/icons";
import { Popover } from "@/ui/Popover";
import { Sheet } from "@/ui/Sheet";

const Manual = lazy(() => import("@/app/panels/Manual").then((m) => ({ default: m.ManualPanel })));
const LONG = 700;

function AgentText({ m }: { m: Message }) {
  const [open, setOpen] = useState(false);
  const long = m.status === "complete" && m.content.length > LONG;
  return (
    <div className="relative mt-1.5">
      <div className={cn(long && !open && "max-h-[230px] overflow-hidden")}>
        <Markdown className="ros-prose">{m.content}</Markdown>
      </div>
      {long && (
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="mt-1 text-[13px] text-ros-muted underline-offset-4 hover:text-ros-ink hover:underline"
        >
          {open ? "Show less" : "Show all"}
        </button>
      )}
    </div>
  );
}

const MessageView = memo(function MessageView({ m, agent }: { m: Message; agent: Agent | undefined }) {
  if (m.author_type === "system")
    return (
      <div data-testid="drawer-event" className="flex items-start gap-2 text-[12.5px] text-ros-muted">
        <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-ros-line2" aria-hidden="true" />
        <span>{m.content}</span>
      </div>
    );
  if (m.author_type === "user")
    return (
      <div
        data-testid="drawer-message"
        data-author="you"
        title={clock(m.created_at)}
        className="ml-10 rounded-2xl bg-ros-mine px-3.5 py-2.5 leading-relaxed whitespace-pre-wrap"
      >
        {m.content}
        {Array.isArray(m.data.files) && m.data.files.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1 whitespace-normal">
            {(m.data.files as string[]).map((f) => (
              <span
                key={f}
                className="rounded-md bg-ros-card px-1.5 py-0.5 font-code text-[11.5px] text-ros-muted"
              >
                {f}
              </span>
            ))}
          </div>
        )}
      </div>
    );
  const look = agentLook(agent?.position ?? 0, agent?.color);
  const typing = m.status === "streaming" && !m.content;
  return (
    <div data-testid="drawer-message" data-author={agent?.handle ?? "agent"} title={clock(m.created_at)}>
      <div className="flex items-center gap-1.5 text-xs text-ros-muted">
        <AgentMark {...look} size={14} />
        {agent?.name ?? "Agent"}
        {m.status === "error" && <span className="text-[var(--ros-agent-4)]">· failed</span>}
      </div>
      {typing ? (
        <div className="ros-typing mt-2.5" aria-label={`${agent?.name ?? "Agent"} is writing`}>
          {[0, 1, 2].map((i) => (
            <span key={i} style={{ background: toneColor(look.tone) }} />
          ))}
        </div>
      ) : (
        <AgentText m={m} />
      )}
    </div>
  );
});

/** Isolated composer so keystrokes never re-render the message list or Markdown trees. */
const DrawerComposer = memo(function DrawerComposer({
  pid,
  mode,
  thread,
  current,
}: {
  pid: string;
  mode: Mode | undefined;
  thread: string;
  current: Agent | undefined;
}) {
  const [text, setText] = useState("");
  const [goal, setGoal] = useState(false);
  const [doneWhen, setDoneWhen] = useState("");
  const autopilot = (useProject()?.limits.autopilot_rounds ?? 0) > 0;
  const asGoal = goal && !current;
  const [refs, setRefs] = useState<string[]>([]);
  const [filesWanted, setFilesWanted] = useState(false);
  const { data: allFiles } = useFiles(pid, filesWanted);
  const fileOptions = (allFiles ?? []).filter((f) => f.type === "file");
  const qc = useQueryClient();
  const send = useMutation({
    mutationFn: (body: { content: string; mode: "goal" | "chat"; files: string[]; done_when: string }) =>
      api.post(p(pid, "/messages"), { ...body, thread }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["messages", pid] });
      qc.invalidateQueries({ queryKey: ["agent-status", pid] });
    },
    onError: (_e, body) => {
      setText((t) => t || body.content);
      setRefs((r) => (r.length ? r : body.files));
      setDoneWhen((d) => d || body.done_when);
    },
  });
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const content = text.trim();
    if (!content || send.isPending) return;
    send.mutate({
      content,
      mode: asGoal ? "goal" : "chat",
      files: refs,
      done_when: asGoal && autopilot ? doneWhen.trim() : "",
    });
    setText("");
    setRefs([]);
    setDoneWhen("");
    setGoal(false);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  return (
    <>
      {(refs.length > 0 || (goal && !current && !text && mode === "mock")) && (
        <div className="mx-5 mb-1 flex flex-wrap items-center gap-1.5 text-[12.5px]">
          {refs.map((f) => (
            <span
              key={f}
              className="inline-flex items-center gap-1 rounded-md bg-ros-soft py-0.5 pr-0.5 pl-2 font-code text-[11.5px]"
            >
              {f}
              <button
                type="button"
                aria-label={`Remove ${f}`}
                onClick={() => setRefs(refs.filter((x) => x !== f))}
                className="flex h-6 w-6 items-center justify-center rounded text-ros-muted hover:text-ros-ink"
              >
                <CloseIcon size={10} />
              </button>
            </span>
          ))}
          {goal && !current && !text && mode === "mock" && (
            <button
              type="button"
              data-testid="demo-goal"
              onClick={() => setText(DEMO_GOAL)}
              className="text-ros-muted underline-offset-4 hover:text-ros-ink hover:underline"
            >
              Use the demo goal
            </button>
          )}
        </div>
      )}
      {asGoal && autopilot && (
        <div className="mx-5 mb-1">
          <label htmlFor="done-when" className="sr-only">
            Done when
          </label>
          <input
            id="done-when"
            value={doneWhen}
            maxLength={4000}
            onChange={(e) => setDoneWhen(e.target.value)}
            placeholder="Done when… (autopilot re-plans until this holds; optional)"
            className="h-8 w-full rounded-lg border border-ros-line bg-ros-card px-2.5 text-[12.5px] outline-none placeholder:text-ros-muted"
          />
        </div>
      )}
      <form
        onSubmit={submit}
        className="mx-4 mt-2 mb-[18px] flex items-end gap-2 rounded-[18px] border border-ros-line bg-ros-card p-1.5 pl-2"
      >
        {!current && (
          <Chip
            selected={goal}
            onClick={() => setGoal(!goal)}
            className="h-9 shrink-0"
            title="Start a workflow"
          >
            Goal
          </Chip>
        )}
        <Popover
          label="Reference a workspace file"
          className="shrink-0 self-center"
          panelClassName="top-auto bottom-[calc(100%+14px)] -left-2 w-[300px] p-1.5"
          trigger={
            <span
              onPointerDown={() => setFilesWanted(true)}
              onClick={() => setFilesWanted(true)}
              className="flex h-9 w-7 items-center justify-center text-ros-muted"
            >
              <PlusIcon size={16} />
            </span>
          }
        >
          <div className="max-h-64 overflow-y-auto">
            {fileOptions.length === 0 && (
              <p className="px-2.5 py-2 text-[12.5px] text-ros-muted">No files yet. Add them in Files.</p>
            )}
            {fileOptions.map((f) => {
              const on = refs.includes(f.path);
              return (
                <button
                  key={f.path}
                  type="button"
                  aria-pressed={on}
                  disabled={!on && refs.length >= 5}
                  onClick={() => setRefs(on ? refs.filter((x) => x !== f.path) : [...refs, f.path])}
                  className={cn(
                    "block min-h-9 w-full truncate rounded-lg px-2.5 text-left font-code text-[12px] hover:bg-ros-hover disabled:opacity-50",
                    on && "bg-ros-hover text-ros-ink",
                  )}
                >
                  {f.path}
                </button>
              );
            })}
          </div>
        </Popover>
        <label htmlFor="drawer-input" className="sr-only">
          {current ? `Message ${current.name}` : "Message the team"}
        </label>
        <textarea
          id="drawer-input"
          rows={1}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          placeholder={
            goal ? "What should the team find out?" : current ? `Message ${current.name}` : "Message the team"
          }
          className="max-h-40 min-h-9 min-w-0 flex-1 resize-none bg-transparent py-2 text-[14.5px] outline-none placeholder:text-ros-muted"
        />
        <Button
          type="submit"
          variant="primary"
          size="icon"
          aria-label="Send"
          disabled={!text.trim() || send.isPending}
          className="h-9 w-9 rounded-full"
        >
          <ArrowUpIcon />
        </Button>
      </form>
      {send.error && (
        <p role="alert" className="-mt-3 mb-3 px-5 text-[12.5px] text-[var(--ros-agent-4)]">
          {(send.error as Error).message}
        </p>
      )}
    </>
  );
});

export function Drawer({
  pid,
  mode,
  thread,
  onThread,
  agents,
  status,
  messages: propMessages,
  onShowWaiting,
  openWork = true,
  onClose,
}: {
  pid: string;
  mode: Mode | undefined;
  thread: string;
  onThread: (t: string) => void;
  agents: Agent[];
  status: AgentStatus[] | undefined;
  messages?: Message[] | undefined;
  onShowWaiting: () => void;
  openWork?: boolean;
  onClose?: () => void;
}) {
  const { data: fetchedMessages } = useMessages(pid, propMessages === undefined);
  const messages = propMessages ?? fetchedMessages;
  const byId = useMemo(() => Object.fromEntries(agents.map((a) => [a.id, a])), [agents]);
  const current = thread === "team" ? undefined : byId[thread];
  const shown = useMemo(
    () => (messages ?? []).filter((m) => (m.thread ?? "team") === thread),
    [messages, thread],
  );
  const needs = (status ?? []).filter((s) => s.status === "needs").length;
  const { data: workflows } = useWorkflows(pid);
  const latest = workflows?.[0];
  const live = latest && !["completed", "cancelled"].includes(latest.status) ? latest : undefined;
  const { data: manual } = useManual(pid);
  const relay = (manual ?? []).filter(
    (r) => r.status === "pending" && (!current || r.agent_id === current.id),
  ).length;
  const [manualOpen, setManualOpen] = useState(false);

  const scroller = useRef<HTMLDivElement>(null);
  const last = shown.at(-1);
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 240 || last?.author_type === "user")
      el.scrollTop = el.scrollHeight;
  }, [last?.id, last?.content.length, last?.author_type, thread]);

  return (
    <section
      aria-label="Conversation"
      className={cn(
        "flex-col bg-ros-side",
        onClose
          ? "flex h-[82dvh] rounded-t-[26px]"
          : "hidden w-[360px] shrink-0 border-l border-ros-line lg:flex",
      )}
    >
      <header className="flex min-h-[68px] items-center gap-2.5 px-5 py-4">
        {current ? (
          <>
            <Button variant="ghost" size="icon" aria-label="Back to team" onClick={() => onThread("team")}>
              ←
            </Button>
            <AgentMark {...agentLook(current.position, current.color)} size={22} />
            <div className="min-w-0">
              <div className="truncate font-medium">{current.name}</div>
              <ModelSwitcher
                pid={pid}
                agent={current}
                mode={mode}
                className="text-xs text-ros-muted"
                panelClassName="-left-[86px] w-[320px]"
              />
            </div>
            {openWork && (
              <Link
                to={`/p/${pid}/a/${current.id}`}
                className="ml-auto shrink-0 text-[13px] text-ros-muted hover:text-ros-ink"
              >
                Open work →
              </Link>
            )}
          </>
        ) : (
          <>
            <span className="font-medium">Team</span>
            <span className="text-xs text-ros-muted">{agents.length} agents</span>
            {needs > 0 && (
              <Button variant="quiet" size="sm" className="ml-auto" onClick={onShowWaiting}>
                {needs} waiting
              </Button>
            )}
          </>
        )}
        {onClose && (
          <Button
            variant="ghost"
            size="icon"
            aria-label="Close conversation"
            className={cn("-mr-2 shrink-0", !(current && openWork) && !(needs > 0 && !current) && "ml-auto")}
            onClick={onClose}
          >
            <CloseIcon />
          </Button>
        )}
      </header>
      {!current && live && (
        <div
          data-testid="workflow-strip"
          className="mx-5 mb-2 flex items-center gap-2 rounded-xl bg-ros-soft py-1 pr-1 pl-3 text-[13px]"
        >
          <span className="min-w-0 flex-1 truncate" title={live.error ?? live.goal}>
            {workflowPhrase(live.status, live.phase)}
          </span>
          <WorkflowControls pid={pid} wid={live.id} status={live.status} />
        </div>
      )}

      {relay > 0 && (
        <div
          data-testid="manual-strip"
          className="mx-5 mb-2 flex items-center gap-2 rounded-xl bg-ros-soft py-1 pr-1 pl-3 text-[13px]"
        >
          <span className="min-w-0 flex-1 truncate">
            {relay} {relay === 1 ? "prompt" : "prompts"} to relay by hand
          </span>
          <Button variant="quiet" size="sm" onClick={() => setManualOpen(true)}>
            Open
          </Button>
        </div>
      )}
      <Sheet
        open={manualOpen}
        onClose={() => setManualOpen(false)}
        label="Manual Chat"
        title="Manual Chat"
        subtitle="Copy a prompt into the web app, paste the whole reply back, and import it. The workflow continues automatically."
        className="max-w-3xl"
      >
        {manualOpen && (
          <Suspense fallback={null}>
            <Manual agentId={current?.id} />
          </Suspense>
        )}
      </Sheet>

      <div
        ref={scroller}
        aria-live="polite"
        data-testid="drawer-log"
        className="flex min-h-0 flex-1 flex-col gap-[18px] overflow-y-auto px-5 pt-1 pb-3"
      >
        {shown.map((m) => (
          <MessageView key={m.id} m={m} agent={m.agent_id ? byId[m.agent_id] : undefined} />
        ))}
      </div>

      <DrawerComposer pid={pid} mode={mode} thread={thread} current={current} />
    </section>
  );
}
