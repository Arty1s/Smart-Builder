"use client";

import React from "react";
import { executionModeDescription, EXECUTION_MODE_OPTIONS } from "@/lib/executionModes";

export type ModeSelectorProps = {
  value?: string;
  onChange?: (value: string) => void;
  className?: string;
};

export default function ModeSelector({ value = "AUTO", onChange, className = "" }: ModeSelectorProps) {
  const current = String(value || "AUTO").toUpperCase();
  return (
    <div className={`space-y-2 ${className}`}>
      <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Execution mode">
        {EXECUTION_MODE_OPTIONS.map((opt) => {
          const selected = opt.value === current;
          return (
            <button
              key={opt.value}
              type="button"
              role="radio"
              aria-checked={selected}
              title={opt.description}
              onClick={() => onChange?.(opt.value)}
              className={`rounded-xl border px-3 py-2 text-left transition-colors ${
                selected
                  ? "border-[var(--accent)] bg-[var(--accent-subtle)]"
                  : "border-[var(--border)] bg-[var(--panel)] hover:border-[var(--border-strong)] hover:bg-[var(--hover)]"
              }`}
            >
              <div className="text-sm font-medium text-[var(--text)]">{opt.label}</div>
              <div className="text-xs text-[var(--muted)]">{opt.description}</div>
            </button>
          );
        })}
      </div>
      <p className="text-xs text-[var(--muted)]">
        Helper text: choose the execution strategy that fits your request.
      </p>
    </div>
  );
}
