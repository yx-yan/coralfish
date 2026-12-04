import { useMutation } from "@tanstack/react-query";
import { Paperclip, Send, Sparkles, Target, X } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { api, p } from "@/lib/api";
import { useAgents, useFiles } from "@/lib/queries";
import { cn, DEMO_GOAL } from "@/lib/utils";
import { Button } from "./ui/button";
import { ErrorNote } from "./ui/page";
import { Badge } from "./ui/badge";

export function Composer({ pid }: { pid: string }) {
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"goal" | "chat">("goal");
  const [files, setFiles] = useState<string[]>([]);
  const [picker, setPicker] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const { data: agents } = useAgents(pid);
  const { data: allFiles } = useFiles(pid);
  const fileOptions = useMemo(() => (allFiles ?? []).filter((f) => f.type === "file"), [allFiles]);

  const send = useMutation({
    mutationFn: () => api.post(p(pid, "/messages"), { content: text, mode, files }),
    onSuccess: () => {
      setText("");
      setFiles([]);
    },
  });
  const submit = () => {
    if (text.trim() && !send.isPending) send.mutate();
  };

  return (
    <div className="border-t border-zinc-200 bg-white px-3 py-3 sm:px-6 dark:border-zinc-800 dark:bg-zinc-950">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <div
          className="inline-flex rounded-md border border-zinc-200 p-0.5 text-xs dark:border-zinc-800"
          role="tablist"
        >
          {(["goal", "chat"] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="tab"
              aria-selected={mode === m}
              onClick={() => setMode(m)}
              className={cn(
                "inline-flex items-center gap-1 rounded px-2 py-1 font-medium",
                mode === m
                  ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                  : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200",
              )}
            >
              {m === "goal" ? <Target className="h-3 w-3" /> : <Send className="h-3 w-3" />}
              {m === "goal" ? "Goal" : "Chat"}
            </button>
          ))}
        </div>
        <span className="hidden text-xs text-zinc-500 sm:inline">
          {mode === "goal"
            ? "The Research Manager plans tasks, delegates them and asks you before key decisions."
            : `Mention an agent to address them directly: ${(agents ?? []).map((a) => "@" + a.handle).join(" ")}`}
        </span>
        {mode === "goal" && !text && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            onClick={() => setText(DEMO_GOAL)}
            data-testid="demo-goal"
          >
            <Sparkles className="h-3.5 w-3.5" /> Use demo goal
          </Button>
        )}
      </div>
      {files.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-1">
          {files.map((f) => (
            <Badge key={f} tone="sky">
              {f}
              <button
                type="button"
                aria-label={`Remove ${f}`}
                onClick={() => setFiles(files.filter((x) => x !== f))}
              >
                <X className="h-3 w-3" />
              </button>
            </Badge>
          ))}
        </div>
      )}
      <div className="relative flex items-end gap-2 rounded-lg border border-zinc-200 bg-white p-1.5 focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/20 dark:border-zinc-800 dark:bg-zinc-900">
        <Button
          size="icon"
          variant="ghost"
          aria-label="Reference a workspace file"
          onClick={() => setPicker((v) => !v)}
        >
          <Paperclip className="h-4 w-4" />
        </Button>
        {picker && (
          <div className="absolute bottom-12 left-0 z-10 max-h-64 w-80 overflow-auto rounded-md border border-zinc-200 bg-white py-1 shadow-lg dark:border-zinc-800 dark:bg-zinc-900">
            {fileOptions.length === 0 && (
              <div className="px-3 py-2 text-xs text-zinc-500">No files yet. Upload them in Files.</div>
            )}
            {fileOptions.map((f) => (
              <button
                key={f.path}
                type="button"
                className="block w-full truncate px-3 py-1.5 text-left text-xs hover:bg-zinc-100 dark:hover:bg-zinc-800"
                onClick={() => {
                  if (!files.includes(f.path) && files.length < 5) setFiles([...files, f.path]);
                  setPicker(false);
                }}
              >
                {f.path}
              </button>
            ))}
          </div>
        )}
        <textarea
          ref={ref}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          rows={Math.min(6, Math.max(1, text.split("\n").length))}
          placeholder={mode === "goal" ? "Describe a research goal for the team…" : "Message the team…"}
          aria-label="Message"
          className="max-h-40 min-h-8 flex-1 resize-none bg-transparent py-1.5 text-sm outline-none placeholder:text-zinc-400"
        />
        <Button
          variant="primary"
          onClick={submit}
          disabled={!text.trim() || send.isPending}
          aria-label="Send"
        >
          {mode === "goal" ? "Start" : "Send"}
          <Send className="h-3.5 w-3.5" />
        </Button>
      </div>
      <ErrorNote error={send.error} />
    </div>
  );
}
