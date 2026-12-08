"use client";

import React from "react";
import { BarChart3, Code, PenLine, Search } from "lucide-react";

export type Category = {
  id: string;
  title: string;
  description: string;
  icon: React.ReactNode;
  placeholder: string;
};

export const CATEGORIES: Category[] = [
  { id: "build", title: "Build & code", description: "Create, debug, and improve code", icon: <Code size={20} />, placeholder: "Describe the code you want to build or fix..." },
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
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 w-full">
      {CATEGORIES.map((cat) => {
        const active = selected === cat.id;
        return (
          <button
            key={cat.id}
            type="button"
            onClick={() => onSelect(cat.id)}
            className={`text-left rounded-2xl border p-4 transition-colors ${
              active
                ? "border-[var(--accent)] bg-[var(--accent-subtle)]"
                : "border-[var(--border)] bg-[var(--panel)] hover:border-[var(--accent)] hover:bg-[var(--hover)]"
            }`}
          >
            <div className={`mb-3 ${active ? "text-[var(--accent)]" : "text-[var(--text-secondary)]"}`}>
              {cat.icon}
            </div>
            <div className="text-sm font-semibold text-[var(--text)]">{cat.title}</div>
            <div className="text-xs text-[var(--muted)] mt-1">{cat.description}</div>
          </button>
        );
      })}
    </div>
  );
}