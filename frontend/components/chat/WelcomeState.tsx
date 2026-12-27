"use client";

import React, { useEffect, useState } from "react";
import Mascot from "@/components/chat/Mascot";

function greeting(hour: number): string {
  if (hour < 5) return "Up late";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

/**
 * Empty-chat hero. The composer is passed in as children so the owl can stand
 * behind it: the mascot is cropped by the composer's top edge.
 */
export default function WelcomeState({ name, children }: { name?: string | null; children?: React.ReactNode }) {
  // Set after mount: the server doesn't know the visitor's local time.
  const [hello, setHello] = useState("Welcome back");
  useEffect(() => setHello(greeting(new Date().getHours())), []);

  return (
    <div className="w-full">
      <div className="flex items-end justify-between gap-6">
        <div className="min-w-0 pb-8 animate-fade-up">
          <p className="mb-3 text-[15px] font-medium text-[var(--text-secondary)]">
            {hello}
            {name ? `, ${name}` : ""}
          </p>
          <h1
            className="font-semibold tracking-[-0.045em] text-[var(--text)]"
            style={{ fontSize: "clamp(38px, 5vw, 64px)", lineHeight: 1.02 }}
          >
            What’s on <span className="text-aurora">your mind?</span>
          </h1>
          <p className="mt-4 max-w-[46ch] text-balance text-[16px] leading-relaxed text-[var(--text-secondary)] sm:text-[17px]">
            Just type. Skept sends it to the right model and shows you the receipt.
          </p>
        </div>
        <div className="relative hidden h-[236px] w-[250px] shrink-0 overflow-hidden md:block" aria-hidden="true">
          <div className="absolute inset-0 bg-[radial-gradient(closest-side,rgba(91,134,255,0.42),transparent)]" />
          <div className="absolute left-1/2 top-3 -translate-x-1/2">
            <div className="animate-float">
              <Mascot size={400} alt="" priority className="!max-w-none" />
            </div>
          </div>
        </div>
      </div>
      <div className="relative">{children}</div>
    </div>
  );
}
