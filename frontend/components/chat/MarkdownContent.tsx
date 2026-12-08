"use client";

import React, { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import hljs from "highlight.js";

import "highlight.js/styles/github-dark.css";

function transformMath(text: string): string {
  // Render inline math $...$ as inline code spans (minimal, no KaTeX).
  const parts = text.split(/(```[\s\S]*?```)/g);
  return parts
    .map((part, i) => {
      if (i % 2 === 1) return part;
      return part.replace(/\$([^$\n]+)\$/g, "`$1`");
    })
    .join("");
}

function CodeBlock({ inline, className, children }: any) {
  const [copied, setCopied] = useState(false);
  const code = String(children ?? "").replace(/\n$/, "");
  const langMatch = /language-(\w+)/.exec(className || "");
  const lang = langMatch ? langMatch[1] : "";

  if (inline) {
    return <code className={className}>{children}</code>;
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

  return (
    <div className="relative group my-2">
      <button
        type="button"
        onClick={copy}
        className="absolute right-2 top-2 text-xs px-2 py-1 rounded border border-[var(--border)] bg-[var(--panel)] text-[var(--muted)] opacity-0 group-hover:opacity-100 transition-opacity"
      >
        {copied ? "Copied" : "Copy"}
      </button>
      <pre className="overflow-auto rounded-md border border-[var(--border)] bg-[#0b0d12] p-3 text-xs">
        <code
          className={className}
          dangerouslySetInnerHTML={{ __html: highlighted }}
        />
        <span className="sr-only">{code}</span>
      </pre>
    </div>
  );
}

export default function MarkdownContent({ content }: { content: string }) {
  const processed = transformMath(content || "");
  return (
    <div className="prose max-w-none text-sm">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ code: CodeBlock }}>
        {processed}
      </ReactMarkdown>
    </div>
  );
}
