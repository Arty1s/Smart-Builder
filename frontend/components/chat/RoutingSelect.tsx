"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import type { Model } from "@/lib/types";
import { ChevronDown, Sparkles } from "lucide-react";

const OPTIONS = [
  { value: "auto", label: "Auto", desc: "Let Skept pick the best model for the task." },
  { value: "quality", label: "Quality", desc: "Highest quality outputs, cost secondary." },
  { value: "balanced", label: "Balanced", desc: "Balance quality, cost, and speed." },
  { value: "efficiency", label: "Efficiency", desc: "Optimize for cost efficiency." },
  { value: "speed", label: "Speed", desc: "Fastest responses." },
  { value: "manual", label: "Manual", desc: "Choose a specific model yourself." },
];

export default function RoutingSelect({
  value = "auto",
  manualModel = "",
  onChange,
  onManualModel,
  compact = false,
}: {
  value?: string;
  manualModel?: string;
  onChange?: (v: string) => void;
  onManualModel?: (v: string) => void;
  compact?: boolean;
}) {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [models, setModels] = useState<Model[]>([]);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    (async () => {
      try {
        const ms = await api.get<Model[]>("/models");
        if (!cancelled) setModels(Array.isArray(ms) ? ms : []);
      } catch {
        // ignore
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user]);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const current = OPTIONS.find((o) => o.value === String(value).toLowerCase()) || OPTIONS[0];
  const isManual = String(value).toLowerCase() === "manual";

  const modelOptions = useMemo(
    () =>
      models.map((m) => ({
        value: m.name || m.display_name || String(m.id),
        label: m.display_name || m.name || `Model ${m.id}`,
      })),
    [models]
  );

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={`flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--panel)] px-3 py-2 text-sm text-[var(--text)] hover:bg-[var(--hover)] transition-colors ${
          compact ? "" : "min-w-[150px]"
        }`}
      >
        <Sparkles size={16} className="text-[var(--accent)]" />
        <span className="font-medium">{current.label}</span>
        <ChevronDown size={14} className="text-[var(--muted)] ml-auto" />
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-2 w-72 rounded-2xl border border-[var(--border)] bg-[var(--panel)] shadow-lg p-2">
          <div className="space-y-1">
            {OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => {
                  onChange?.(opt.value);
                  if (opt.value !== "manual") setOpen(false);
                }}
                className={`w-full text-left rounded-xl px-3 py-2 transition-colors ${
                  opt.value === String(value).toLowerCase()
                    ? "bg-[var(--accent-subtle)]"
                    : "hover:bg-[var(--hover)]"
                }`}
              >
                <div className="text-sm font-medium text-[var(--text)]">{opt.label}</div>
                <div className="text-xs text-[var(--muted)]">{opt.desc}</div>
              </button>
            ))}
          </div>
          {isManual && (
            <div className="mt-2 pt-2 border-t border-[var(--border)]">
              <label className="text-xs text-[var(--muted)] mb-1 block">Model</label>
              <select
                value={manualModel}
                onChange={(e) => onManualModel?.(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border)] rounded-xl px-3 py-2 text-sm text-[var(--text)]"
              >
                <option value="">Select a model…</option>
                {modelOptions.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      )}
    </div>
  );
}