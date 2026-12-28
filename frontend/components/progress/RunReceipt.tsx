"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowUpRight, FlaskConical, ShieldCheck } from "lucide-react";
import { getReceipt, type Receipt } from "@/lib/progress";

const REASONS: Record<string, string> = {
  best_overall: "Best overall fit",
  strongest: "Strongest test scores",
  cheapest: "Lowest cost",
  fastest: "Fastest",
};

/** Proof under an answer: which model was picked, what it beat, and what it cost. */
export default function RunReceipt({ executionId }: { executionId: number }) {
  const [r, setReceipt] = useState<Receipt | null>(null);
  useEffect(() => {
    let live = true;
    setReceipt(null);
    getReceipt(executionId)
      .then((next) => live && setReceipt(next))
      .catch(() => {}); // the answer stands on its own
    return () => {
      live = false;
    };
  }, [executionId]);

  if (!r || r.status !== "COMPLETED") return null;
  const top = Math.max(...r.ranking.map((c) => c.score), 0.0001);
  const facts = [
    r.seconds !== null && !r.simulated ? `${r.seconds < 10 ? r.seconds.toFixed(1) : Math.round(r.seconds)} s` : null,
    r.cost_usd && !r.simulated ? `$${r.cost_usd < 0.01 ? r.cost_usd.toFixed(4) : r.cost_usd.toFixed(2)}` : null,
    `Your task no. ${r.task_number}`,
  ].filter(Boolean);

  return (
    <section className="tile tone-blue p-4 animate-fade-up sm:p-5" aria-label="Why this model">
      {r.model ? (
        <>
          <div className="flex items-start gap-3">
            <span className="win-icon chip-icon h-10 w-10 rounded-xl" aria-hidden="true">
              <ShieldCheck size={20} />
            </span>
            <div className="min-w-0">
              <p className="text-[17px] font-semibold leading-snug tracking-[-0.015em]">{r.chosen_by === "you" ? "You picked" : "Skept picked"} {r.model.name}</p>
              <p className="text-[13px] text-[var(--text-secondary)]">
                {r.chosen_by === "you" ? "Your choice for this task" : r.considered > 1 ? `Compared with ${r.considered - 1} other ${r.considered === 2 ? "model" : "models"} for this task` : "The one model connected right now"}
              </p>
            </div>
          </div>
          {r.ranking.length > 1 ? (
            <ol className="mt-4 space-y-2" aria-label="Match score">
              {r.ranking.map((c, i) => (
                <li key={c.name} className="grid grid-cols-[minmax(0,9rem)_1fr_2.2rem] items-center gap-3 text-[13px]">
                  <span className={`truncate ${c.picked ? "font-semibold text-[var(--text)]" : "text-[var(--text-secondary)]"}`}>{c.name}</span>
                  <span className={`rank-bar ${c.picked ? "is-picked" : ""}`}>
                    <span style={{ width: `${Math.max(3, (c.score / top) * 100)}%`, animationDelay: `${i * 90}ms` }} />
                  </span>
                  <span className="text-right tabular-nums text-[var(--text-secondary)]">{Math.round(c.score * 100)}</span>
                </li>
              ))}
            </ol>
          ) : null}
          {r.reasons.length ? (
            <ul className="mt-4 flex flex-wrap gap-2">
              {r.reasons.map((k) => (
                <li key={k} className="rounded-full bg-[rgba(52,211,153,0.13)] px-3 py-1 text-[12.5px] font-medium text-[#6ee7b7]">{REASONS[k] ?? k}</li>
              ))}
            </ul>
          ) : null}
        </>
      ) : null}
      {r.simulated ? (
        <p className={`flex items-start gap-2 text-[13px] text-[var(--warning)] ${r.model ? "mt-4" : ""}`}>
          <FlaskConical size={15} className="mt-0.5 shrink-0" />
          {r.model
            ? "Test mode: the choice is real, but a stand-in wrote this answer instead of the model."
            : "Test mode: no AI model is connected yet, so a stand-in wrote this answer."}
        </p>
      ) : null}
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-[var(--hairline)] pt-3 text-[12.5px] tabular-nums text-[var(--text-secondary)]">
        {facts.map((f) => <span key={f}>{f}</span>)}
        <Link href={`/executions/${r.execution_id}`} className="ml-auto inline-flex items-center gap-1 font-medium text-[var(--accent-text)] hover:underline">
          Full receipt <ArrowUpRight size={13} />
        </Link>
      </div>
    </section>
  );
}
