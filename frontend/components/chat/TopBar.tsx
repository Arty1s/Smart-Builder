"use client";

import Link from "next/link";
import React from "react";
import { useTheme } from "@/lib/theme";
import { Home, Moon, Sun } from "lucide-react";

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const isDark = resolvedTheme === "dark";
  return (
    <div
      role="group"
      aria-label="Theme"
      className="inline-flex items-center rounded-xl border border-[var(--border)] bg-[var(--panel)] p-1"
    >
      <button
        type="button"
        onClick={() => setTheme("light")}
        aria-pressed={!isDark}
        aria-label="Light theme"
        className={`rounded-lg p-1.5 ${!isDark ? "bg-[var(--hover)] text-[var(--text)] shadow-[var(--shadow-sm)]" : "text-[var(--muted)] hover:text-[var(--text)]"}`}
      >
        <Sun size={15} />
      </button>
      <button
        type="button"
        onClick={() => setTheme("dark")}
        aria-pressed={isDark}
        aria-label="Dark theme"
        className={`rounded-lg p-1.5 ${isDark ? "bg-[var(--hover)] text-[var(--text)] shadow-[var(--shadow-sm)]" : "text-[var(--muted)] hover:text-[var(--text)]"}`}
      >
        <Moon size={15} />
      </button>
    </div>
  );
}

/**
 * Chat header. Routing lives in the composer (one control, next to Send),
 * so the header stays quiet: where you are, and the theme.
 */
export default function TopBar({
  title,
}: {
  title?: string | null;
  routingPolicy?: string;
  manualModel?: string;
  onRoutingPolicy?: (v: string) => void;
  onManualModel?: (v: string) => void;
}) {
  return (
    <div className="flex shrink-0 items-center justify-between gap-4 px-5 py-3.5 sm:px-8">
      <div className="flex min-w-0 items-center gap-2 text-sm">
        <Link
          href="/chat"
          className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--panel)] px-3 py-1.5 font-medium text-[var(--text)] hover:border-[var(--border-strong)]"
        >
          <Home size={15} className="text-[var(--accent-text)]" />
          <span>Workspace</span>
        </Link>
        {title ? (
          <>
            <span className="text-[var(--muted)]">/</span>
            <span className="truncate text-[var(--text-secondary)]">{title}</span>
          </>
        ) : null}
      </div>
      <ThemeToggle />
    </div>
  );
}
