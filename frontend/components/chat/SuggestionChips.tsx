"use client";

import React from "react";

/** Starter prompts. Picking a task type swaps in prompts for that task. */
const DEFAULT = [
  "Compare 2–3 models for my task",
  "Summarize a document",
  "Debug this code",
  "Analyze a dataset",
];

const BY_CATEGORY: Record<string, string[]> = {
  build: ["Fix this function and add tests", "Review my code for bugs", "Build a REST API for a to-do app"],
  research: ["Explain LLM routing with pros and cons", "Compare Postgres and SQLite", "Summarize a document"],
  write: ["Draft a product launch email", "Make this text shorter and clearer", "Outline a blog post"],
  analyze: ["Find key trends in this CSV", "Explain what changed month to month", "Suggest charts for this data"],
};

export default function SuggestionChips({
  category,
  onPick,
}: {
  category?: string | null;
  onPick?: (text: string) => void;
}) {
  const prompts = (category && BY_CATEGORY[category]) || DEFAULT;
  return (
    <div key={category ?? "default"} className="flex flex-wrap justify-center gap-2 animate-fade-up">
      {prompts.map((text) => (
        <button
          key={text}
          type="button"
          onClick={() => onPick?.(text)}
          className="rounded-full border border-[var(--hairline-strong)] bg-[rgba(148,170,230,0.06)] px-4 py-2 text-[13px] text-[var(--text-secondary)] hover:border-[rgba(124,196,255,0.6)] hover:bg-[rgba(148,170,230,0.14)] hover:text-[var(--text)]"
        >
          {text}
        </button>
      ))}
    </div>
  );
}
