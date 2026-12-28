"use client";

import { useEffect, useState } from "react";
import { Check } from "lucide-react";
import { STAGE_ORDER } from "@/lib/chatRun";

export type LivePick = { considered: number; name: string | null };

const DOING: Record<string, string> = {
  Understanding: "Reading your task",
  "Selecting model": "Comparing models",
  Working: "Building your answer",
  Collaborating: "Agents working together",
  Verifying: "Checking the result",
};

/** What the run is doing right now. Every step comes from a real event, never a timer. */
export default function RunStages({ stage, pick }: { stage: string | null; pick: LivePick | null }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, []);
  const at = Math.max(0, STAGE_ORDER.indexOf(stage || ""));
  // Collaborating only happens in multi-agent runs, so it is not promised up front.
  const steps = STAGE_ORDER.filter((s) => s !== "Collaborating" || s === stage);
  return (
    <div className="tile tone-blue w-full max-w-[560px] p-4" role="status">
      <div className="flex items-baseline justify-between gap-3">
        <p className="run-shimmer text-[15px] font-semibold">{DOING[STAGE_ORDER[at]]}</p>
        <span className="text-[12.5px] tabular-nums text-[var(--muted)]" aria-hidden="true">{seconds}s</span>
      </div>
      <ol className="mt-3 flex gap-1.5" aria-hidden="true">
        {steps.map((s) => {
          const i = STAGE_ORDER.indexOf(s);
          return <li key={s} className={`run-step ${i < at ? "is-done" : i === at ? "is-now" : ""}`} />;
        })}
      </ol>
      {pick?.name ? (
        <p className="mt-3 flex items-center gap-2 text-[13px] text-[var(--text-secondary)] animate-fade-up">
          <Check size={14} className="shrink-0 text-[var(--success)]" />
          <span>
            Using <span className="font-medium text-[var(--text)]">{pick.name}</span>
            {pick.considered > 1 ? `, picked from ${pick.considered} models` : ""}
          </span>
        </p>
      ) : null}
    </div>
  );
}
