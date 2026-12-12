"use client";

import React from "react";
import { BarChart3, Code2, PenLine, Search } from "lucide-react";

export type Category = {
  id: string;
  title: string;
  description: string;
  icon: React.ReactNode;
  placeholder: string;
};

export const CATEGORIES: Category[] = [
  { id: "build", title: "Build & code", description: "Create, debug, and improve code", icon: <Code2 size={20} />, placeholder: "Describe the code you want to build or fix..." },
  { id: "research", title: "Research", description: "Find, analyze, and synthesize information", icon: <Search size={20} />, placeholder: "What would you like to research?" },
  { id: "write", title: "Write", description: "Draft, edit, and polish any content", icon: <PenLine size={20} />, placeholder: "What would you like to write?" },
  { id: "analyze", title: "Analyze", description: "Explore data, spot patterns, and get insights", icon: <BarChart3 size={20} />, placeholder: "What data or question should I analyze?" },
];

export default function CategoryCards({
  selected,
  onSelect,
}: {
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="grid w-full grid-cols-2 gap-3 xl:grid-cols-4" role="radiogroup" aria-label="Task type">
      {CATEGORIES.map((cat) => {
        const active = selected === cat.id;
        return (
          <button
            key={cat.id}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onSelect(cat.id)}
            className={`group relative flex flex-col items-start justify-start overflow-hidden rounded-2xl border p-4 text-left transition-all hover:-translate-y-0.5 ${
              active
                ? "border-[var(--accent)] bg-[var(--accent-subtle)] shadow-[0_0_0_1px_var(--accent),0_12px_30px_-12px_var(--accent-ring)]"
                : "border-[var(--border)] bg-[var(--panel)] hover:border-[var(--border-strong)] hover:shadow-[var(--shadow-md)]"
            }`}
          >
            <div
              className={`mb-3 inline-flex h-9 w-9 items-center justify-center rounded-xl ${
                active ? "bg-[var(--accent)] text-white" : "bg-[var(--panel-2)] text-[var(--accent-text)] group-hover:bg-[var(--accent-subtle)]"
              }`}
            >
              {cat.icon}
            </div>
            <div className="text-[15px] font-semibold text-[var(--text)]">{cat.title}</div>
            <div className="mt-1 text-[12.5px] leading-snug text-[var(--text-secondary)]">{cat.description}</div>
          </button>
        );
      })}
    </div>
  );
}
