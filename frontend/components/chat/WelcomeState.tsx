"use client";

import React from "react";
import Image from "next/image";

const SUGGESTIONS = [
  "Summarize a document",
  "Compare models for a task",
  "Write and debug code",
  "Analyze data and trends",
];

export default function WelcomeState({ onSuggest }: { onSuggest?: (text: string) => void }) {
  return (
    <div className="flex flex-col items-center justify-center gap-4 py-16 text-center">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/skept-owl.svg" alt="Skept owl" className="w-16 h-16" />
      <div>
        <h1 className="text-2xl font-semibold">Skept</h1>
        <p className="text-[var(--muted)] text-sm mt-1">
          We challenge your blind loyalty towards AIs.
        </p>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 w-full max-w-md">
        {SUGGESTIONS.map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => onSuggest?.(s)}
            className="text-left px-3 py-2 rounded-md border border-[var(--border)] bg-[var(--panel)] text-sm hover:bg-[var(--bg)] transition-colors"
          >
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}
