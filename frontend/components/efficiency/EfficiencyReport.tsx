"use client";

import { useEffect, useState } from "react";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import EvidenceBadge from "@/components/efficiency/EvidenceBadge";
import DetailedComparison from "@/components/efficiency/DetailedComparison";
import {
  getEfficiency,
  type EfficiencyReport,
  type Counterfactual,
} from "@/lib/costApi";

const COMPETITOR_LABELS: Record<string, string> = {
  claude: "Claude",
  openai_codex: "OpenAI/Codex",
  openai: "OpenAI/Codex",
  codex: "OpenAI/Codex",
  gemini: "Gemini",
};

function labelFor(competitor: string): string {
  return COMPETITOR_LABELS[competitor.toLowerCase()] || competitor;
}

function fmtUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "Not available";
  const decimals = Math.abs(v) < 0.01 ? 4 : 2;
  return `$${v.toFixed(decimals)}`;
}

function fmtDuration(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "Not available";
  return `${v} s`;
}

function renderList(v: unknown): string {
  if (v == null) return "Not available";
  if (Array.isArray(v)) {
    const parts = v.map((x) => {
      if (typeof x === "string") return x;
      if (x && typeof x === "object") {
        const o = x as Record<string, unknown>;
        return String(o.name ?? o.model ?? o.model_name ?? o.display_name ?? "object");
      }
      return String(x);
    });
    return parts.length ? parts.join(", ") : "Not available";
  }
  if (typeof v === "object") return "object";
  return String(v);
}

interface Props {
  executionId: number;
  routingExplanation?: string | null;
}

export default function EfficiencyReport({ executionId, routingExplanation }: Props) {
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<EfficiencyReport | null>(null);
  const [fetched, setFetched] = useState(false);
  const [showDetailed, setShowDetailed] = useState(false);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const r = await getEfficiency(executionId);
      setReport(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load efficiency report");
      setReport(null);
    } finally {
      setLoading(false);
      setFetched(true);
    }
  };

  useEffect(() => {
    if (expanded && !fetched) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expanded, fetched]);

  const counterfactuals: Counterfactual[] = report?.counterfactuals ?? [];
  const routingText = report?.routing_explanation ?? routingExplanation ?? null;

  const centralValues = counterfactuals
    .map((c) => c.cost_central_usd)
    .filter((x): x is number => typeof x === "number" && Number.isFinite(x));
  const maxBar = Math.max(report?.actual_cost_usd ?? 0, ...centralValues, 0) || 1;

  const isMockReport = (() => {
    if (report?.is_demo || counterfactuals.some((c) => c.is_demo)) return true;
    const mu = report?.models_used;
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
      }
      return false;
    };
    if (Array.isArray(mu) && mu.some(checkItem)) return true;
    if (mu && typeof mu === "object" && !Array.isArray(mu)) {
      for (const [k, v] of Object.entries(mu as Record<string, unknown>)) {
        if (/mock|demo|simulated/i.test(k)) return true;
        if (checkItem(v)) return true;
      }
    }
    const cost = report?.actual_cost_usd;
    const hasCost = cost != null && Number(cost) !== 0 && Number.isFinite(Number(cost));
    const mixLabels = Array.isArray(mu) ? mu.map((m) => String(typeof m === "string" ? m : (m as any)?.name ?? (m as any)?.model ?? m)) : [];
    const allUnknown = mixLabels.length > 0 && mixLabels.every((m) => m.toLowerCase() === "unknown");
    const unknownModels = !mu || (Array.isArray(mu) && mu.length === 0) || allUnknown;
    if (!hasCost && unknownModels) return true;
    return false;
  })();
  const hasDemo = isMockReport;

  return (
    <Card className="space-y-3">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-center justify-between text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] rounded"
      >
        <span className="font-semibold">Efficiency report</span>
        <span className="text-[var(--text-secondary)] text-sm">{expanded ? "Collapse" : "Expand"}</span>
      </button>

      {expanded && (
        <div className="space-y-4 pt-2 border-t border-[var(--border)]">
          {loading && <p className="text-sm text-[var(--text-secondary)]">Loading...</p>}
          {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
          {!loading && !error && !report && fetched && (
            <p className="text-sm text-[var(--muted)]">No efficiency report available.</p>
          )}

          {report && (
            <>
              {hasDemo && (
                <span className="inline-block text-xs px-2 py-0.5 rounded bg-[var(--warning-bg)] text-[var(--warning)] border border-[var(--warning-line)]">
                  Demonstration data
                </span>
              )}

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm">
                <div className="space-y-1">
                  <div className="text-[var(--text-secondary)]">Actual cost <EvidenceBadge evidence={isMockReport ? "SIMULATED" : "MEASURED"} /></div>
                  <div>{fmtUsd(report.actual_cost_usd)}</div>
                  {isMockReport && (
                    <div className="text-xs text-[var(--warning)]">Simulated — mock execution, not real spend</div>
                  )}
                </div>
                <div className="space-y-1">
                  <div className="text-[var(--text-secondary)]">Duration <EvidenceBadge evidence="MEASURED" /></div>
                  <div>{fmtDuration(report.duration_s)}</div>
                </div>
                <div className="space-y-1">
                  <div className="text-[var(--text-secondary)]">Models used <EvidenceBadge evidence="MEASURED" /></div>
                  <div>{renderList(report.models_used)}</div>
                </div>
                <div className="space-y-1">
                  <div className="text-[var(--text-secondary)]">Agents used <EvidenceBadge evidence="MEASURED" /></div>
                  <div>{renderList(report.agents_used)}</div>
                </div>
              </div>

              <div className="space-y-2">
                <div className="font-medium text-sm">Per-competitor comparison</div>
                {counterfactuals.length === 0 && (
                  <p className="text-sm text-[var(--muted)]">No competitor estimates available.</p>
                )}
                {counterfactuals.map((c, idx) => {
                  const central = c.cost_central_usd;
                  const pct = central != null && maxBar > 0 ? (central / maxBar) * 100 : 0;
                  const savings =
                    central != null && report.actual_cost_usd != null && central > 0
                      ? ((central - report.actual_cost_usd) / central) * 100
                      : null;
                  return (
                    <div key={idx} className="space-y-1">
                      <div className="flex items-center justify-between text-sm">
                        <span>{labelFor(c.competitor)}</span>
                        <span className="flex items-center gap-2">
                          <span>{central == null ? "Not available" : fmtUsd(central)}</span>
                          <EvidenceBadge evidence={c.evidence} />
                        </span>
                      </div>
                      <div className="h-2 bg-[var(--hover)] rounded">
                        <div
                          className="h-2 bg-[var(--accent)] rounded"
                          style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                        />
                      </div>
                      <div className="text-xs text-[var(--muted)] flex gap-4">
                        <span>
                          Range: {c.cost_low_usd == null ? "Not available" : fmtUsd(c.cost_low_usd)} —{" "}
                          {c.cost_high_usd == null ? "Not available" : fmtUsd(c.cost_high_usd)}
                        </span>
                        <span>
                          Savings vs this competitor:{" "}
                          {savings == null ? "Unknown" : `${savings.toFixed(1)}%`}{" "}
                          <EvidenceBadge evidence={savings == null ? "UNKNOWN" : "CALCULATED_ESTIMATE"} />
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>

              <div className="space-y-1">
                <div className="font-medium text-sm">Validation summary <EvidenceBadge evidence="MEASURED" /></div>
                <div className="text-sm text-[var(--text)]">
                  {report.validation_summary ? (
                    <ul className="text-xs space-y-1">
                      {Object.entries(report.validation_summary).map(([k, v]) => (
                        <li key={k}>
                          {k}: {typeof v === "object" && v !== null ? "object" : String(v)}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    "Not available"
                  )}
                </div>
              </div>

              <div className="space-y-1">
                <div className="font-medium text-sm">Why these models</div>
                <div className="text-sm text-[var(--text)]">
                  {routingText ? routingText : "Not available"}
                </div>
              </div>

              <div>
                <Button variant="secondary" onClick={() => setShowDetailed((v) => !v)}>
                  {showDetailed ? "Hide detailed comparison" : "Explore detailed comparison"}
                </Button>
              </div>

              {showDetailed && (
                <DetailedComparison executionId={executionId} onClose={() => setShowDetailed(false)} />
              )}
            </>
          )}
        </div>
      )}
    </Card>
  );
}
