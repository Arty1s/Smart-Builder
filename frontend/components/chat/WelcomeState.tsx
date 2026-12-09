"use client";

import React, { useEffect, useState } from "react";
import Mascot from "@/components/chat/Mascot";
import CategoryCards from "@/components/chat/CategoryCards";

export default function WelcomeState({
  selectedCategory,
  onCategorySelect,
}: {
  selectedCategory?: string | null;
  onCategorySelect?: (id: string) => void;
  onSuggest?: (text: string) => void;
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
    <div className="flex flex-col items-center gap-8 py-10 text-center w-full">
      <div>
        <h1 className="font-bold tracking-tight" style={{ fontSize: "clamp(34px, 4vw, 48px)", lineHeight: 1.1 }}>
          <span className="text-[var(--text)]">What&apos;s on </span>
          <span className="text-[var(--accent)]">your mind?</span>
        </h1>
        <p className="mt-3 text-[18px] sm:text-[21px] text-[var(--text-secondary)]">
          One workspace. The right intelligence for every task.
        </p>
      </div>
      <div className="relative flex items-center justify-center">
        <div
          className="absolute rounded-full"
          style={{
            width: 300,
            height: 180,
            background: "var(--accent-subtle)",
            opacity: 0.9,
            filter: "none",
          }}
        />
        <div className="relative">
          <Mascot size={240} />
        </div>
      </div>
      {showHint && (
        <div className="w-full max-w-2xl rounded-[10px] border border-[var(--border)] bg-[var(--panel)] p-4 text-left text-sm">
          <div className="font-semibold mb-1">Get started in 3 steps</div>
          <ol className="list-decimal pl-5 text-[var(--text-secondary)] space-y-1">
            <li>Create a project from the sidebar.</li>
            <li>Type your task in the chat and send it.</li>
            <li>Review the result and artifacts when it completes.</li>
          </ol>
          <button type="button" onClick={dismissHint} className="mt-2 text-xs text-[var(--accent-text)] hover:underline">Dismiss</button>
        </div>
      )}
      <CategoryCards selected={selectedCategory ?? null} onSelect={(id) => onCategorySelect?.(id)} />
    </div>
  );
}