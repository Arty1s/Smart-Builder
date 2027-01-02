"use client";

import React, { useContext, useState } from "react";
import { CanvasContext } from "@/components/canvas/CanvasContext";
import { previewLanguage } from "@/lib/canvas";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import hljs from "highlight.js";

import "highlight.js/styles/github-dark.css";

function transformMath(text: string): string {
  const parts = text.split(/(```[\s\S]*?```)/g);
  return parts
    .map((part, i) => {
      if (i % 2 === 1) return part;
      return part.replace(/\$([^$\n]+)\$/g, "`$1`");
    })
    .join("");
}

function CodeBlock({ className, children }: any) {
  const [copied, setCopied] = useState(false);
  const openInCanvas = useContext(CanvasContext);
  const raw = String(children ?? "");
  const code = raw.replace(/\n$/, "");
  const langMatch = /language-(\w+)/.exec(className || "");
  const lang = langMatch ? langMatch[1] : "";
  // react-markdown 9+ no longer passes `inline`. Fenced blocks always carry a
  // trailing newline (or a language class); inline code never does.
  const inline = !langMatch && !raw.includes("\n");

  if (inline) {
    return (
      <code className="rounded bg-[var(--panel)] px-1 py-0.5 text-[0.9em] font-mono border border-[var(--border)]">
        {children}
      </code>
    );
  }

  let highlighted = code;
  try {
    if (lang && hljs.getLanguage(lang)) {
      highlighted = hljs.highlight(code, { language: lang }).value;
    } else {
      highlighted = hljs.highlightAuto(code).value;
    }
  } catch {
    highlighted = code;
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    } catch {
      // ignore
    }
  };

  const canPreview = openInCanvas !== null && previewLanguage(lang, code) !== null;

  return (
    <div className="relative group my-3">
      <button
        type="button"
        onClick={copy}
        aria-label={copied ? "Copied code" : "Copy code"}
        className="absolute right-2 top-2 text-xs px-2 py-1 rounded border border-[var(--border)] bg-[var(--panel)] text-[var(--muted)] opacity-0 group-hover:opacity-100 focus-visible:opacity-100 transition-opacity focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
      >
        {copied ? "Copied" : "Copy"}
      </button>
      <pre className="overflow-auto rounded-md border border-[var(--border)] bg-[var(--panel)] p-3 text-xs font-mono leading-relaxed">
        <code
          className={className}
          dangerouslySetInnerHTML={{ __html: highlighted }}
        />
        <span className="sr-only">{code}</span>
      </pre>
      {canPreview ? (
        <button
          type="button"
          onClick={() => openInCanvas(code)}
          className="mt-1.5 rounded-lg border border-[var(--border)] px-2.5 py-1 text-[12.5px] font-medium text-[var(--text-secondary)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
        >
          Open in canvas
        </button>
      ) : null}
    </div>
  );
}

// CodeBlock draws its own <pre>, so the default wrapper would nest one inside another.
function PreBlock({ children }: any) {
  return <>{children}</>;
}

export default function MarkdownContent({ content }: { content: string }) {
  const processed = transformMath(content || "");
  return (
    <div
      className="max-w-none text-[15px] leading-relaxed
        [&_h1]:text-xl [&_h1]:font-semibold [&_h1]:mt-4 [&_h1]:mb-2
        [&_h2]:text-lg [&_h2]:font-semibold [&_h2]:mt-4 [&_h2]:mb-2
        [&_h3]:text-base [&_h3]:font-semibold [&_h3]:mt-3 [&_h3]:mb-1
        [&_p]:my-2
        [&_ul]:list-disc [&_ul]:pl-5 [&_ul]:my-2
        [&_ol]:list-decimal [&_ol]:pl-5 [&_ol]:my-2
        [&_li]:my-1
        [&_a]:text-[var(--accent-text)] [&_a]:underline
        [&_blockquote]:border-l-2 [&_blockquote]:border-[var(--border)] [&_blockquote]:pl-3 [&_blockquote]:text-[var(--muted)]
        [&_table]:w-full [&_table]:border-collapse [&_table]:my-3
        [&_th]:border [&_th]:border-[var(--border)] [&_th]:px-2 [&_th]:py-1 [&_th]:bg-[var(--panel)] [&_th]:text-left
        [&_td]:border [&_td]:border-[var(--border)] [&_td]:px-2 [&_td]:py-1
        [&_hr]:border-[var(--border)] [&_hr]:my-4
        [&_strong]:font-semibold"
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ code: CodeBlock, pre: PreBlock }}>
        {processed}
      </ReactMarkdown>
    </div>
  );
}