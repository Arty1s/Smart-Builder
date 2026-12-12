"use client";

import React, { useEffect, useState } from "react";
import { X } from "lucide-react";
import Mascot from "@/components/chat/Mascot";
import CategoryCards from "@/components/chat/CategoryCards";

export default function WelcomeState({
  selectedCategory,
  onCategorySelect,
  name,
}: {
  selectedCategory?: string | null;
  onCategorySelect?: (id: string) => void;
  onSuggest?: (text: string) => void;
  name?: string | null;
}) {
  const [showHint, setShowHint] = useState(false);
  useEffect(() => {
    try {
      if (!localStorage.getItem("skept:firstRunHintDismissed")) setShowHint(true);
    } catch {}
  }, []);
  const dismissHint = () => {
    setShowHint(false);
    try { localStorage.setItem("skept:firstRunHintDismissed", "1"); } catch {}
  };
  return (
    <div className="relative w-full">
      <div className="grid items-center gap-6 lg:grid-cols-[minmax(0,1fr)_300px] xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 animate-fade-up">
          {name ? <div className="mb-3 text-[15px] font-medium text-[var(--text-secondary)]">Welcome back, {name}</div> : null}
          <h1 className="font-bold tracking-[-0.03em] text-[var(--text)]" style={{ fontSize: "clamp(34px, 4.2vw, 56px)", lineHeight: 1.04 }}>
            What’s on <span className="text-gradient-accent">your mind?</span>
          </h1>
          <p className="mt-3 text-[17px] text-[var(--text-secondary)] sm:text-[19px]">
            One workspace. The right intelligence for every task.
          </p>
          <div className="mt-7">
            <CategoryCards selected={selectedCategory ?? null} onSelect={(id) => onCategorySelect?.(id)} />
          </div>
        </div>
        <div className="relative hidden h-[360px] items-end justify-center lg:flex" aria-hidden="true">
          <div className="absolute bottom-3 left-1/2 h-10 w-[78%] -translate-x-1/2 rounded-[50%] border border-[var(--accent-ring)] bg-[var(--accent-subtle)] shadow-[0_0_40px_6px_var(--accent-subtle)]" />
          <div className="absolute inset-0 rounded-full bg-[radial-gradient(closest-side,var(--accent-subtle),transparent)]" />
          <div className="relative animate-float pb-5">
            <Mascot size={330} alt="" priority />
          </div>
        </div>
      </div>
      {showHint && (
        <div className="mt-6 flex items-start gap-4 rounded-2xl border border-[var(--border)] bg-[var(--panel)] p-4 text-left text-sm">
          <Mascot size={40} variant="head" alt="" />
          <div className="flex-1">
            <div className="font-semibold">New here? Three steps:</div>
            <ol className="mt-1 flex flex-col gap-x-6 gap-y-1 text-[var(--text-secondary)] sm:flex-row">
              <li><span className="text-[var(--accent-text)]">1.</span> Pick a task type or just type.</li>
              <li><span className="text-[var(--accent-text)]">2.</span> Skept routes it to the right model(s).</li>
              <li><span className="text-[var(--accent-text)]">3.</span> Review the result and the receipt.</li>
            </ol>
          </div>
          <button type="button" onClick={dismissHint} aria-label="Dismiss" className="rounded-lg p-1 text-[var(--muted)] hover:bg-[var(--hover)] hover:text-[var(--text)]">
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
