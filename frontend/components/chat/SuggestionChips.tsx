"use client";

import React from "react";
import { BarChart3, Code, FileText, GitCompare } from "lucide-react";

const CHIPS = [
  { label: "Compare 2–3 models", icon: <GitCompare size={14} /> },
  { label: "Summarize a document", icon: <FileText size={14} /> },
  { label: "Debug this code", icon: <Code size={14} /> },
  { label: "Analyze a dataset", icon: <BarChart3 size={14} /> },
];

export default function SuggestionChips({ onPick }: { onPick?: (text: string) => void }) {
  return (
    <div className="flex flex-wrap gap-2 justify-center">
      {CHIPS.map((chip) => (
        <button
          key={chip.label}
          type="button"
          onClick={() => onPick?.(chip.label)}
          className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--panel)] px-4 py-2 text-sm text-[var(--text-secondary)] hover:text-[var(--accent)] hover:border-[var(--accent)] hover:bg-[var(--accent-subtle)] transition-colors"
        >
          <span className="text-[var(--accent)]">{chip.icon}</span>
          {chip.label}
        </button>
      ))}
    </div>
  );
}