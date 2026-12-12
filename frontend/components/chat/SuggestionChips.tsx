"use client";

import React from "react";
import { ArrowUpRight, BarChart3, Code2, FileText, GitCompare } from "lucide-react";

const CHIPS = [
  { label: "Compare 2–3 models for my task", icon: <GitCompare size={14} /> },
  { label: "Summarize a document", icon: <FileText size={14} /> },
  { label: "Debug this code", icon: <Code2 size={14} /> },
  { label: "Analyze a dataset", icon: <BarChart3 size={14} /> },
];

export const EXAMPLES = [
  {
    title: "Research a topic",
    prompt: "Explain LLM routing strategies with pros and cons.",
    icon: <FileText size={18} />,
  },
  {
    title: "Write and debug code",
    prompt: "Fix this Python function and add tests.",
    icon: <Code2 size={18} />,
  },
  {
    title: "Analyze data",
    prompt: "Find key trends in this CSV and summarize insights.",
    icon: <BarChart3 size={18} />,
  },
];

export default function SuggestionChips({ onPick }: { onPick?: (text: string) => void }) {
  return (
    <div className="flex flex-wrap justify-center gap-2">
      {CHIPS.map((chip) => (
        <button
          key={chip.label}
          type="button"
          onClick={() => onPick?.(chip.label)}
          className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--panel)] px-3.5 py-1.5 text-[13px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-ring)] hover:bg-[var(--accent-subtle)] hover:text-[var(--text)]"
        >
          <span className="text-[var(--accent-text)]">{chip.icon}</span>
          {chip.label}
        </button>
      ))}
    </div>
  );
}

export function ExampleCards({ onPick }: { onPick?: (text: string) => void }) {
  return (
    <div>
      <div className="mb-3 flex items-center gap-3 text-[12px] text-[var(--muted)]">
        <span className="h-px flex-1 bg-[var(--border)]" />
        or try an example
        <span className="h-px flex-1 bg-[var(--border)]" />
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        {EXAMPLES.map((ex) => (
          <button
            key={ex.title}
            type="button"
            onClick={() => onPick?.(ex.prompt)}
            className="group flex items-start gap-3 rounded-2xl border border-[var(--border)] bg-[var(--panel)] p-4 text-left transition-all hover:border-[var(--border-strong)] hover:shadow-[var(--shadow-md)]"
          >
            <span className="mt-0.5 text-[var(--accent-text)]">{ex.icon}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-[14px] font-semibold text-[var(--text)]">{ex.title}</span>
              <span className="mt-1 block text-[13px] leading-snug text-[var(--text-secondary)]">“{ex.prompt}”</span>
            </span>
            <ArrowUpRight size={16} className="text-[var(--muted)] transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[var(--text)]" />
          </button>
        ))}
      </div>
    </div>
  );
}
