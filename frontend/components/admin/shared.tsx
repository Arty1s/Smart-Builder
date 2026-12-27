"use client";

import { useState } from "react";

export function usd(v: number | null | undefined, opts: { precise?: boolean } = {}): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  const n = Number(v);
  if (n !== 0 && Math.abs(n) < 0.01 && opts.precise) return `${n < 0 ? "-" : ""}$${Math.abs(n).toFixed(4)}`;
  return n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
}

export function compact(n: number | null | undefined): string {
  return Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(n || 0);
}

export function pct(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${Math.round(v * 100)}%`;
}

export function relTime(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const diff = Date.now() - new Date(iso).getTime();
  const m = Math.round(diff / 60000);
  if (m < 1) return "Just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  if (d < 60) return `${d} d ago`;
  return new Date(iso).toLocaleDateString();
}

export function shortDay(day: string): string {
  return new Date(day + "T00:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function Section({ title, subtitle, actions, children }: { title: string; subtitle?: string; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="surface p-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-[var(--text)]">{title}</h2>
          {subtitle ? <p className="text-[12.5px] text-[var(--muted)]">{subtitle}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--panel-2)] p-3">
      <div className="text-[12px] text-[var(--muted)]">{label}</div>
      <div className="mt-1 text-[18px] font-semibold tabular-nums">{value}</div>
      {hint ? <div className="mt-1 text-[11.5px] text-[var(--muted)]">{hint}</div> : null}
    </div>
  );
}

export function Meter({ value, label }: { value: number; label: string }) {
  const w = Math.max(0, Math.min(100, value * 100));
  return (
    <div className="h-2 rounded-full bg-[var(--panel-2)]" role="progressbar" aria-label={label} aria-valuenow={Math.round(w)} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-2 rounded-full ${value > 0.85 ? "bg-[var(--danger)]" : value > 0.6 ? "bg-[var(--warning)]" : "bg-[var(--accent)]"}`} style={{ width: `${w}%` }} />
    </div>
  );
}

export function BarChart({ days, values, fmt, label }: { days: string[]; values: number[]; fmt: (v: number) => string; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 520, H = 190, padL = 58, padB = 24, padT = 10;
  const plotW = W - padL - 6, plotH = H - padB - padT;
  const max = Math.max(...values, 0) || 1;
  const step = plotW / Math.max(values.length, 1);
  const barW = Math.max(2, Math.min(16, step - 2));
  const labelEvery = Math.max(1, Math.ceil(values.length / 5));
  const allZero = values.every((v) => v === 0);
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-[190px] w-full" role="img" aria-label={`${label} per day`} onMouseLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((f, i) => {
          const y = padT + plotH - f * plotH;
          return (
            <g key={i}>
              <line x1={padL} x2={W - 6} y1={y} y2={y} stroke="var(--border)" strokeDasharray={i === 0 ? undefined : "3 4"} />
              {!allZero && <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="12" fill="var(--muted)">{fmt(f * max)}</text>}
            </g>
          );
        })}
        {values.map((v, i) => {
          const bh = (v / max) * plotH;
          const x = padL + i * step + (step - barW) / 2;
          const r = Math.min(4, bh, barW / 2);
          return (
            <g key={days[i]} onMouseEnter={() => setHover(i)}>
              <rect x={padL + i * step} y={padT} width={step} height={plotH} fill="transparent" />
              {bh > 0 && (
                <path
                  d={`M${x},${padT + plotH} V${padT + plotH - bh + r} Q${x},${padT + plotH - bh} ${x + r},${padT + plotH - bh} H${x + barW - r} Q${x + barW},${padT + plotH - bh} ${x + barW},${padT + plotH - bh + r} V${padT + plotH} Z`}
                  fill="var(--chart-1)"
                  opacity={hover === null || hover === i ? 1 : 0.45}
                />
              )}
              {i % labelEvery === 0 && (
                <text x={padL + i * step + step / 2} y={H - 5} textAnchor="middle" fontSize="12" fill="var(--muted)">{shortDay(days[i])}</text>
              )}
            </g>
          );
        })}
        {allZero && (
          <text x={padL + plotW / 2} y={padT + plotH / 2} textAnchor="middle" fontSize="13" fill="var(--muted)">Nothing in this range yet</text>
        )}
      </svg>
      {hover !== null && (
        <div
          className="pointer-events-none absolute top-0 rounded-lg border border-[var(--border)] bg-[var(--panel)] px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-md)]"
          style={{ left: `${((padL + (hover + 0.5) * step) / W) * 100}%`, transform: "translateX(-50%)" }}
        >
          <div className="text-[var(--muted)]">{shortDay(days[hover])}</div>
          <div className="font-semibold tabular-nums">{fmt(values[hover])}</div>
        </div>
      )}
    </div>
  );
}
