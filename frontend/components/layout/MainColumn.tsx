"use client";

import React from "react";
import { usePathname } from "next/navigation";
import AlertBubble from "@/components/admin/AlertBubble";

// Routes that manage their own full-height layout (composer, split panes).
const FULL_BLEED = [/^\/chat(\/|$)/, /^\/projects\/[^/]+/];

export default function MainColumn({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "";
  const fullBleed = FULL_BLEED.some((r) => r.test(pathname));
  return (
    <main id="main" className="relative min-w-0 flex-1 overflow-auto bg-[var(--bg)]">
      {fullBleed ? (
        children
      ) : (
        <div className="mx-auto w-full max-w-[1240px] px-5 py-8 sm:px-8 lg:px-10 lg:py-10 animate-fade-up">{children}</div>
      )}
      <AlertBubble />
    </main>
  );
}
