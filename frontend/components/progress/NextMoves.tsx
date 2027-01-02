"use client";

import { ArrowUpRight } from "lucide-react";

const MOVES = [
  { title: "Make it stronger", prompt: "Review your last answer like a tough expert. Fix the weakest parts and give me the improved version." },
  { title: "Finish it", prompt: "Turn your last answer into a finished version I can use right away." },
  { title: "Go deeper", prompt: "Take the most important part of your last answer and go deeper, with examples." },
  { title: "Challenge it", prompt: "Argue against your last answer. What would a sceptic say, and are they right?" },
];

/** One tap to the next, better version. */
export default function NextMoves({ onPick }: { onPick: (prompt: string) => void }) {
  return (
    <section aria-label="Next moves" className="animate-fade-up">
      <p className="mb-2.5 text-[15px] font-semibold tracking-[-0.01em]">Good. Now make it <span className="text-aurora">excellent.</span></p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {MOVES.map((m) => (
          <button key={m.title} type="button" onClick={() => onPick(m.prompt)} title={m.prompt} className="move press flex items-center justify-between gap-2 rounded-xl px-3.5 py-3 text-left text-[13.5px] font-medium">
            {m.title}
            <ArrowUpRight size={15} className="shrink-0 text-[var(--text)]" />
          </button>
        ))}
      </div>
    </section>
  );
}
