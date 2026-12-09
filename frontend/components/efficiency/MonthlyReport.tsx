"use client";

import React from "react";
import Card from "@/components/ui/Card";
import EmptyState from "@/components/ui/EmptyState";
import EvidenceBadge from "@/components/efficiency/EvidenceBadge";
import type { MonthlyReport } from "@/lib/costApi";

interface MixItem {
  label: string;
  value: number;
}

function modelMix(data: MonthlyReport): MixItem[] {
  const mu = data.models_used;
  const counts = new Map<string, number>();
  const add = (label: string, v: number) => {
    const n = Number.isFinite(v) && v > 0 ? v : 1;
    counts.set(label, (counts.get(label) || 0) + n);
  };
  if (Array.isArray(mu)) {
    for (const item of mu) {
      if (typeof item === "string") {
        add(item, 1);
      } else if (item && typeof item === "object") {
        const o = item as Record<string, unknown>;
        const label = String(
          o.name ?? o.model ?? o.model_name ?? o.display_name ?? "unknown"
        );
        const v = Number(o.count ?? o.usage_count ?? o.tasks ?? o.value ?? 1);
        add(label, Number.isFinite(v) ? v : 1);
      }
    }
  } else if (mu && typeof mu === "object") {
    for (const [k, v] of Object.entries(mu as Record<string, unknown>)) {
      const n = typeof v === "number" ? v : Number(v);
      add(k, Number.isFinite(n) ? n : 1);
    }
  }
  return Array.from(counts.entries()).map(([label, value]) => ({ label, value }));
}

function fmtUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "Not available";
  const decimals = Math.abs(v) < 0.01 ? 4 : 2;
  return `$${v.toFixed(decimals)}`;
}

const COLORS = ["#6366f1", "#22c55e", "#f59e0b", "#ec4899", "#06b6d4", "#a855f7", "#84cc16", "#f97316"];

function Donut({ items }: { items: MixItem[] }) {
  const total = items.reduce((s, x) => s + x.value, 0);
  const radius = 52;
  const circumference = 2 * Math.PI * radius;

  if (total <= 0) {
    return (
      <div className="flex items-center justify-center h-40 text-sm text-[var(--muted)]">
        No model data
      </div>
    );
  }

  let offset = 0;
  const slices = items.map((it, i) => {
    const frac = it.value / total;
    const dash = frac * circumference;
    const slice = { it, i, dash, offset };
    offset += dash;
    return slice;
  });

  return (
    <div className="flex items-center gap-4">
      <svg width="140" height="140" viewBox="0 0 140 140" className="shrink-0">
        <circle cx="70" cy="70" r={radius} fill="none" stroke="#1f2937" strokeWidth="18" />
        {slices.map((sl, i) => (
          <circle
            key={i}
            cx="70"
            cy="70"
            r={radius}
            fill="none"
            stroke={COLORS[i % COLORS.length]}
            strokeWidth="18"
            strokeDasharray={`${sl.dash} ${circumference - sl.dash}`}
            strokeDashoffset={-sl.offset}
            transform="rotate(-90 70 70)"
          />
        ))}
        <text x="70" y="74" textAnchor="middle" className="fill-[var(--text)] text-sm font-semibold">
          {total}
        </text>
      </svg>
      <ul className="text-xs space-y-1">
        {items.map((it, i) => (
          <li key={i} className="flex items-center gap-2">
            <span
              className="inline-block w-3 h-3 rounded-sm"
              style={{ backgroundColor: COLORS[i % COLORS.length] }}
            />
            <span>
              {it.label} ({it.value})
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function hasMockSignals(data: MonthlyReport): boolean {
  if (data.is_demo) return true;
  const mu = data.models_used;
  const checkItem = (item: unknown): boolean => {
    if (typeof item === "string") {
      const l = item.toLowerCase();
      return l.includes("mock") || l.includes("demo") || l.includes("simulated");
    }
    if (item && typeof item === "object") {
      const o = item as Record<string, unknown>;
      if (o.is_mock === true || o.mock === true || o.is_demo === true) return true;
      if (o.provider && typeof o.provider === "object") {
        const p = o.provider as Record<string, unknown>;
        if (p.is_mock === true || p.mock === true) return true;
      }
      if (typeof o.name === "string" && /mock|demo|simulated/i.test(o.name)) return true;
      if (typeof o.model === "string" && /mock|demo|simulated/i.test(o.model)) return true;
    }
    return false;
  };
  if (Array.isArray(mu)) {
    if (mu.some(checkItem)) return true;
  } else if (mu && typeof mu === "object") {
    for (const [k, v] of Object.entries(mu as Record<string, unknown>)) {
      if (/mock|demo|simulated/i.test(k)) return true;
      if (checkItem(v)) return true;
      if (v && typeof v === "object" && (v as Record<string, unknown>).is_mock === true) return true;
    }
  }
  // cautious: actual cost 0/None with unknown models
  const cost = data.total_cost_usd;
  const hasCost = cost != null && Number(cost) !== 0 && Number.isFinite(Number(cost));
  const mix = modelMix(data);
  const allUnknown = mix.length > 0 && mix.every((m) => String(m.label).toLowerCase() === "unknown");
  const unknownModels = !mu || (Array.isArray(mu) && mu.length === 0) || mix.length === 0 || allUnknown;
  if (!hasCost && unknownModels) return true;
  return false;
}

function renderSavingsNode(v: unknown): React.ReactNode {
  if (v == null) return <span className="text-[var(--muted)]">No defined baseline; savings not computed.</span>;
  if (typeof v === "number") {
    return Number.isFinite(v) ? fmtUsd(v) : <span className="text-[var(--muted)]">No defined baseline; savings not computed.</span>;
  }
  if (Array.isArray(v)) {
    if (v.length === 0) return <span className="text-[var(--muted)]">No defined baseline; savings not computed.</span>;
    return (
      <ul className="space-y-1">
        {v.map((item, i) => (
          <li key={i}>{typeof item === "object" ? String((item as any)?.competitor ?? i) : String(item)}</li>
        ))}
      </ul>
    );
  }
  if (typeof v === "object") {
    const entries = Object.entries(v as Record<string, unknown>);
    if (entries.length === 0) return <span className="text-[var(--muted)]">No defined baseline; savings not computed.</span>;
    return (
      <ul className="space-y-1">
        {entries.map(([k, val]) => (
          <li key={k}>
            {k}: {typeof val === "number" ? fmtUsd(val) : typeof val === "object" && val !== null ? fmtUsd((val as any).amount ?? (val as any).value ?? null) : String(val)}
          </li>
        ))}
      </ul>
    );
  }
  const s = String(v).trim();
  if (s === "" || s === "null" || s === "undefined") {
    return <span className="text-[var(--muted)]">No defined baseline; savings not computed.</span>;
  }
  return s;
}

interface Props {
  data: MonthlyReport | null;
  loading?: boolean;
  error?: string | null;
  month?: string;
}

export default function MonthlyReportView({ data, loading, error, month }: Props) {
  if (loading) return <p className="text-sm text-[var(--text-secondary)]">Loading...</p>;
  if (error) return <p className="text-sm text-red-600 dark:text-red-400">{error}</p>;
  if (!data) {
    return (
      <EmptyState
        title={month ? `No data for ${month}.` : "No monthly report data available."}
        mascot
      />
    );
  }

  const mix = modelMix(data);
  const modelsCount = mix.length;
  const hasDemo = Boolean(data.is_demo);
  const simulated = hasMockSignals(data);

  return (
    <Card className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="font-semibold">Monthly report {data.year_month}</div>
        {hasDemo && (
          <span className="inline-block text-xs px-2 py-0.5 rounded bg-yellow-900/60 text-yellow-300 border border-yellow-700">
            Demonstration data
          </span>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm">
        <div className="space-y-1">
          <div className="text-[var(--text-secondary)]">Tasks completed <EvidenceBadge evidence="MEASURED" /></div>
          <div>{data.tasks_completed}</div>
        </div>
        <div className="space-y-1">
          <div className="text-[var(--text-secondary)]">Models used <EvidenceBadge evidence="MEASURED" /></div>
          <div>{modelsCount}</div>
        </div>
        <div className="space-y-1">
          <div className="text-[var(--text-secondary)]">Total cost (USD) <EvidenceBadge evidence={simulated ? "SIMULATED" : "MEASURED"} /></div>
          <div>{fmtUsd(data.total_cost_usd)}</div>
          {simulated && (
            <div className="text-xs text-amber-600 dark:text-amber-400">Simulated — mock execution, not real spend</div>
          )}
        </div>
        <div className="space-y-1">
          <div className="text-[var(--text-secondary)]">Savings vs reference <EvidenceBadge evidence="CALCULATED_ESTIMATE" /></div>
          <div>{renderSavingsNode(data.savings_vs_reference)}</div>
        </div>
      </div>

      <div className="space-y-2">
        <div className="font-medium text-sm">Model mix</div>
        <Donut items={mix} />
      </div>

      {data.aggregates != null && typeof data.aggregates === "object" && (
        <div className="space-y-1">
          <div className="font-medium text-sm">Aggregates</div>
          <ul className="text-xs space-y-1">
            {Object.entries(data.aggregates as Record<string, unknown>).map(([k, v]) => (
              <li key={k}>
                {k}: {Array.isArray(v) ? v.length : typeof v === "object" && v !== null ? "object" : String(v)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}
