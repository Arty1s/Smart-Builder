"use client";

import React from "react";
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
            background: "#E8EFFF",
            opacity: 0.9,
            filter: "none",
          }}
        />
        <div className="relative">
          <Mascot size={240} />
        </div>
      </div>
      <CategoryCards selected={selectedCategory ?? null} onSelect={(id) => onCategorySelect?.(id)} />
    </div>
  );
}