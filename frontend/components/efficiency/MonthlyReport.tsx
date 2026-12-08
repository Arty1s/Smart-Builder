"use client";

import React from "react";
import Card from "@/components/ui/Card";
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
      <div className="flex items-center justify-center h-40 text-sm text-gray-500">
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
        <text x="70" y="74" textAnchor="middle" className="fill-gray-100 text-sm font-semibold">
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

function renderSavings(v: unknown): string {
  if (v == null) return "Unknown";
  if (typeof v === "number") return Number.isFinite(v) ? fmtUsd(v) : "Unknown";
  if (typeof v === "object") {
    try {
      return JSON.stringify(v);
    } catch {
      return "Unknown";
    }
  }
  return String(v);
}

interface Props {
  data: MonthlyReport | null;
  loading?: boolean;
  error?: string | null;
  month?: string;
}

export default function MonthlyReportView({ data, loading, error, month }: Props) {
  if (loading) return <p className="text-sm text-gray-400">Loading...</p>;
  if (error) return <p className="text-sm text-red-400">{error}</p>;
  if (!data) {
    return (
      <Card className="space-y-2">
        <div className="font-semibold">Monthly report</div>
        <p className="text-sm text-gray-500">
          {month ? `No data for ${month}.` : "No monthly report data available."}
        </p>
      </Card>
    );
  }

  const mix = modelMix(data);
  const modelsCount = mix.length;
  const hasDemo = Boolean(data.is_demo);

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
          <div className="text-gray-400">Tasks completed <EvidenceBadge evidence="MEASURED" /></div>
          <div>{data.tasks_completed}</div>
        </div>
        <div className="space-y-1">
          <div className="text-gray-400">Models used <EvidenceBadge evidence="MEASURED" /></div>
          <div>{modelsCount}</div>
        </div>
        <div className="space-y-1">
          <div className="text-gray-400">Total cost (USD) <EvidenceBadge evidence="MEASURED" /></div>
          <div>{fmtUsd(data.total_cost_usd)}</div>
        </div>
        <div className="space-y-1">
          <div className="text-gray-400">Savings vs reference <EvidenceBadge evidence="CALCULATED_ESTIMATE" /></div>
          <div>{renderSavings(data.savings_vs_reference)}</div>
        </div>
      </div>

      <div className="space-y-2">
        <div className="font-medium text-sm">Model mix</div>
        <Donut items={mix} />
      </div>

      {data.aggregates != null && (
        <div className="space-y-1">
          <div className="font-medium text-sm">Aggregates</div>
          <pre className="whitespace-pre-wrap text-xs bg-gray-950/50 p-2 rounded border border-gray-800">
            {JSON.stringify(data.aggregates, null, 2)}
          </pre>
        </div>
      )}
    </Card>
  );
}
