"use client";

import { useEffect, useMemo, useState } from "react";
import { ArrowUp, Shuffle } from "lucide-react";
import { CATEGORIES } from "@/components/chat/CategoryCards";
import { IDEAS, shuffled } from "@/lib/ideas";

const LEAD = { build: "You could build", research: "You could find out", write: "You could write", analyze: "You could work out" };

/** One thing worth building at a time. A new card each tap, no repeats until the deck is through. */
export default function IdeaDeck({ category, onPick }: { category: string | null; onPick: (prompt: string) => void }) {
  // Shuffled after mount, because the server and the browser would deal different cards.
  const [deck, setDeck] = useState(IDEAS);
  const [at, setAt] = useState(0);
  useEffect(() => setDeck(shuffled(IDEAS)), []);
  useEffect(() => setAt(0), [category]);
  const cards = useMemo(() => (category ? deck.filter((i) => i.category === category) : deck), [deck, category]);
  const idea = cards[at % cards.length];
  const cat = CATEGORIES.find((c) => c.id === idea.category);

  const next = () => {
    if (at + 1 >= cards.length) setDeck(shuffled(IDEAS));
    setAt((at + 1) % cards.length);
  };

  return (
    <section className={`tile tone-${cat?.tone ?? "blue"} flex flex-col gap-4 p-5 sm:flex-row sm:items-center`} aria-label="An idea to build">
      <div key={idea.title} className="idea-in flex min-w-0 flex-1 items-center gap-4" aria-live="polite">
        <span className="chip-icon h-12 w-12 rounded-2xl" aria-hidden="true">{cat?.icon}</span>
        <div className="min-w-0">
          <p className="text-[13px] text-[var(--text-secondary)]">{LEAD[idea.category]}</p>
          <p className="text-[19px] font-semibold leading-snug tracking-[-0.02em]">{idea.title}</p>
        </div>
      </div>
      <div className="flex gap-2">
        <button type="button" onClick={next} className="move press inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-xl px-4 text-[14px] font-medium sm:flex-none">
          <Shuffle size={16} /> Another
        </button>
        <button type="button" onClick={() => onPick(idea.prompt)} className="btn-primary press inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-xl px-4 text-[14px] font-semibold text-white sm:flex-none">
          Use this <ArrowUp size={16} />
        </button>
      </div>
    </section>
  );
}
