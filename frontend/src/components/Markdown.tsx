"use client";

import { Children, isValidElement, memo, useRef } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";
import { normalizeMath } from "@/lib/math";
import rehypeHighlight from "rehype-highlight";
import { CopyButton } from "./ui";

function CodeBlock({ children }: { children?: React.ReactNode }) {
  const ref = useRef<HTMLPreElement>(null);
  let lang = "";
  Children.forEach(children, (c) => {
    if (isValidElement<{ className?: string }>(c)) {
      const m = /language-([\w-]+)/.exec(c.props.className ?? "");
      if (m) lang = m[1];
    }
  });
  return (
    <div className="code-block">
      <header>
        <span>{lang || "text"}</span>
        <CopyButton label="Copy code" text={() => ref.current?.textContent ?? ""} />
      </header>
      <pre ref={ref}>{children}</pre>
    </div>
  );
}

const components: Components = {
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
  ),
};

// Raw HTML in model output is never rendered (react-markdown escapes it by default). Maths is typeset by KaTeX,
// which does not execute scripts or load links (its `trust` option stays off).
function MarkdownImpl({ text }: { text: string }) {
  return (
    <div className="prose-chat">
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: "ignore" }], [rehypeHighlight, { detect: false, ignoreMissing: true }]]}
        components={components}>
        {normalizeMath(text)}
      </ReactMarkdown>
    </div>
  );
}

export const Markdown = memo(MarkdownImpl);
