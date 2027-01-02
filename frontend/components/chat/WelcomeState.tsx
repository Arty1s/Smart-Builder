"use client";

import React, { useEffect, useState } from "react";

function greeting(hour: number): string {
  if (hour < 5) return "Up late";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

/** Empty-chat hero: the greeting and headline, centred above the composer (children). */
export default function WelcomeState({ name, children }: { name?: string | null; children?: React.ReactNode }) {
  // Set after mount: the server doesn't know the visitor's local time.
  const [hello, setHello] = useState("Welcome back");
  useEffect(() => setHello(greeting(new Date().getHours())), []);

  return (
    <div className="w-full">
      <div className="pb-9 text-center animate-fade-up">
        <p className="mb-3 text-[15px] font-medium text-[var(--text)]">
          {hello}
          {name ? `, ${name}` : ""}
        </p>
        <h1
          className="font-semibold tracking-[-0.045em] text-[var(--text)]"
          style={{ fontSize: "clamp(38px, 5vw, 64px)", lineHeight: 1.02 }}
        >
          Build something <span className="text-aurora">great.</span>
        </h1>
        <p className="mx-auto mt-4 max-w-[52ch] text-balance text-[16px] leading-relaxed text-[var(--text)] sm:text-[17px]">
          Describe it. Skept reads the task, compares every model it can use and shows you why the winner won.
        </p>
      </div>
      <div className="relative">{children}</div>
    </div>
  );
}
