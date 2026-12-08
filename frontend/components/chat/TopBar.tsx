"use client";

import Link from "next/link";
import React from "react";
import { useTheme } from "@/lib/theme";
import RoutingSelect from "@/components/chat/RoutingSelect";
import { Home, Moon, Sun } from "lucide-react";

export default function TopBar({
  routingPolicy,
  manualModel,
  onRoutingPolicy,
  onManualModel,
}: {
  routingPolicy?: string;
  manualModel?: string;
  onRoutingPolicy?: (v: string) => void;
  onManualModel?: (v: string) => void;
}) {
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-[var(--border)] bg-[var(--bg)]">
      <Link href="/chat" className="flex items-center gap-2 text-[var(--text)] font-semibold">
        <Home size={18} className="text-[var(--accent)]" />
        <span>Skept Workspace</span>
      </Link>
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
          aria-label="Toggle theme"
          className="p-2 rounded-xl border border-[var(--border)] bg-[var(--panel)] text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)] transition-colors"
        >
          {resolvedTheme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
        </button>
        <RoutingSelect
          value={routingPolicy}
          manualModel={manualModel}
          onChange={onRoutingPolicy}
          onManualModel={onManualModel}
          compact
        />
      </div>
    </div>
  );
}