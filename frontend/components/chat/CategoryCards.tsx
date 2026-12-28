"use client";

import React from "react";
import { BarChart3, Code2, PenLine, Search } from "lucide-react";

export type Category = {
  id: string;
  tone: string;
  title: string;
  icon: React.ReactNode;
  placeholder: string;
};

export const CATEGORIES: Category[] = [
  { id: "build", tone: "blue", title: "Build & code", icon: <Code2 size={20} />, placeholder: "Describe the code you want to build or fix..." },
  { id: "research", tone: "cyan", title: "Research", icon: <Search size={20} />, placeholder: "What would you like to research?" },
  { id: "write", tone: "pink", title: "Write", icon: <PenLine size={20} />, placeholder: "What would you like to write?" },
  { id: "analyze", tone: "amber", title: "Analyze", icon: <BarChart3 size={20} />, placeholder: "What data or question should I analyze?" },
];

export default function CategoryCards({
  selected,
  onSelect,
}: {
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="grid w-full grid-cols-2 gap-3 lg:grid-cols-4" role="radiogroup" aria-label="Task type">
      {CATEGORIES.map((cat) => {
        const active = selected === cat.id;
        return (
          <button
            key={cat.id}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onSelect(cat.id)}
            className={`tile tile-press press tone-${cat.tone} flex items-center gap-3 p-3 text-left`}
          >
            <span className="chip-icon h-9 w-9 rounded-xl" aria-hidden="true">
              {cat.icon}
            </span>
            <span className="text-[14.5px] font-semibold text-[var(--text)]">{cat.title}</span>
          </button>
        );
      })}
    </div>
  );
}
