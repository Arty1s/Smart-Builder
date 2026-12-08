"use client";

import React from "react";

export default function MainColumn({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex-1 min-w-0 overflow-auto bg-[var(--bg)]">
      {children}
    </main>
  );
}