import { memo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import { cn } from "@/lib/utils";

const REMARK_PLAIN = [remarkGfm];
const REMARK_MATH = [remarkGfm, remarkMath];
const REHYPE_PLAIN: never[] = [];
const REHYPE_MATH = [[rehypeKatex, { throwOnError: false, strict: "ignore", trust: false }] as const];
const MD_COMPONENTS: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer noopener">
      {children}
    </a>
  ),
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table>{children}</table>
    </div>
  ),
};

const hasMath = (text: string) => text.includes("$") || text.includes("\\(") || text.includes("\\[");

/** Raw HTML in markdown is never rendered (react-markdown escapes it by default). */
export const Markdown = memo(function Markdown({
  children,
  className,
}: {
  children: string;
  className?: string;
}) {
  const math = hasMath(children);
  return (
    <div className={cn("prose-chat", className)}>
      <ReactMarkdown
        remarkPlugins={math ? REMARK_MATH : REMARK_PLAIN}
        rehypePlugins={math ? (REHYPE_MATH as never) : REHYPE_PLAIN}
        components={MD_COMPONENTS}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
});
