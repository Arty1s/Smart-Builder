"use client";

import { useEffect, useState } from "react";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import EvidenceBadge from "@/components/efficiency/EvidenceBadge";
import {
  getEfficiencyDetailed,
  type DetailedEfficiencyReport,
  type Counterfactual,
  type SubscriptionImpact,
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

function fmtDate(v: string | null | undefined): string {
  if (!v) return "Not available";
  return v;
}

function normalizeSubscriptionImpacts(
  v: DetailedEfficiencyReport["subscription_impacts"]
): SubscriptionImpact[] {
  if (!v) return [];
  if (Array.isArray(v)) return v as SubscriptionImpact[];
  if (typeof v === "object") {
    return Object.entries(v as Record<string, SubscriptionImpact>).map(([k, val]) => ({
      competitor: k,
      ...val,
    }));
  }
  return [];
}

interface Props {
  executionId: number;
  onClose?: () => void;
}

export default function DetailedComparison({ executionId, onClose }: Props) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<DetailedEfficiencyReport | null>(null);
  const [fetched, setFetched] = useState(false);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const r = await getEfficiencyDetailed(executionId);
      setData(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load detailed comparison");
      setData(null);
    } finally {
      setLoading(false);
      setFetched(true);
    }
  };

  useEffect(() => {
    if (!fetched) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetched]);

  const counterfactuals: Counterfactual[] = data?.counterfactuals ?? [];
  const impacts = normalizeSubscriptionImpacts(data?.subscription_impacts);

  // methodology extraction
  const methodologyRaw = data?.methodology;
  let methodologyVersion: string | null = data?.methodology_version ?? null;
  let formulaSteps: string[] = [];
  let adjustmentDefaults: unknown = null;
  let transparencyStatement: string | null = null;
  let qualityCaveat: string | null = null;
  if (methodologyRaw && typeof methodologyRaw === "object") {
    const m = methodologyRaw as Record<string, unknown>;
    if (typeof m.version === "string") methodologyVersion = m.version;
    if (Array.isArray(m.formula_steps)) formulaSteps = m.formula_steps.map(String);
    if (m.adjustment_defaults != null) adjustmentDefaults = m.adjustment_defaults;
    if (typeof m.transparency_statement === "string") transparencyStatement = m.transparency_statement;
    if (typeof m.quality_caveat === "string") qualityCaveat = m.quality_caveat;
  } else if (typeof methodologyRaw === "string") {
    // allow string to carry version-ish text
  }

  const assumptions: string[] = Array.isArray(data?.assumptions)
    ? (data!.assumptions as string[])
    : counterfactuals.flatMap((c) => c.assumptions ?? []);

  const sources = data?.sources ?? [];

  const hasDemo = Boolean(data?.is_demo || counterfactuals.some((c) => c.is_demo));

  return (
    <Card className="space-y-4 border border-[var(--border)]">
      <div className="flex items-center justify-between">
        <div className="font-semibold">Detailed comparison</div>
        {onClose && (
          <Button variant="secondary" onClick={onClose}>
            Close
          </Button>
        )}
      </div>

      {loading && <p className="text-sm text-[var(--text-secondary)]">Loading...</p>}
      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
      {!loading && !error && !data && fetched && (
        <p className="text-sm text-[var(--muted)]">No detailed data available.</p>
      )}

      {data && (
        <>
          {hasDemo && (
            <span className="inline-block text-xs px-2 py-0.5 rounded bg-[var(--warning-bg)] text-[var(--warning)] border border-[var(--warning-line)]">
              Demonstration data
            </span>
          )}

          <div className="space-y-1 text-sm">
            <div className="font-medium">Methodology version</div>
            <div>{methodologyVersion ?? "Not available"}</div>
          </div>

          <div className="space-y-1 text-sm">
            <div className="font-medium">Assumptions</div>
            {assumptions.length === 0 ? (
              <div className="text-[var(--muted)]">Not available</div>
            ) : (
              <ul className="list-disc pl-5 space-y-1">
                {assumptions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            )}
          </div>

          {formulaSteps.length > 0 && (
            <div className="space-y-1 text-sm">
              <div className="font-medium">Formula steps</div>
              <ul className="list-disc pl-5 space-y-1">
                {formulaSteps.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ul>
            </div>
          )}

          {adjustmentDefaults != null && (
            <div className="space-y-1 text-sm">
              <div className="font-medium">Adjustment defaults</div>
              <pre className="whitespace-pre-wrap text-xs bg-[var(--panel)] p-2 rounded border border-[var(--border)]">
                {String(adjustmentDefaults)}
              </pre>
            </div>
          )}

          {transparencyStatement && (
            <div className="space-y-1 text-sm">
              <div className="font-medium">Transparency statement</div>
              <div className="text-[var(--text)]">{transparencyStatement}</div>
            </div>
          )}

          <div className="space-y-1 text-sm">
            <div className="font-medium">Quality caveat</div>
            <div className="text-[var(--text)]">
              {qualityCaveat ?? counterfactuals[0]?.quality_caveat ?? "Equal tokens != equal quality"}
            </div>
          </div>

          <div className="space-y-2 text-sm">
            <div className="font-medium">Sources & verification</div>
            {counterfactuals.length === 0 && sources.length === 0 && (
              <div className="text-[var(--muted)]">Not available</div>
            )}
            {counterfactuals.map((c, idx) => (
              <div key={idx} className="border border-[var(--border)] rounded p-2 space-y-1">
                <div className="flex items-center justify-between">
                  <span>{labelFor(c.competitor)}</span>
                  <EvidenceBadge evidence={c.evidence} />
                </div>
                <div>Confidence: {c.confidence ?? "Not available"}</div>
                <div>
                  Source:{" "}
                  {c.source_url ? (
                    <a
                      href={c.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-[var(--accent-text)] hover:underline"
                    >
                      {c.source_url}
                    </a>
                  ) : (
                    "Not available"
                  )}
                </div>
                <div>Verification date: {fmtDate(c.verification_date)}</div>
                {c.assumptions && c.assumptions.length > 0 && (
                  <div>
                    <div className="text-[var(--text-secondary)]">Assumptions:</div>
                    <ul className="list-disc pl-5">
                      {c.assumptions.map((a, i) => (
                        <li key={i}>{a}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ))}
            {sources.map((s, idx) => (
              <div key={`src-${idx}`} className="border border-[var(--border)] rounded p-2 space-y-1">
                {s.name && <div>{s.name}</div>}
                {s.url && (
                  <a
                    href={s.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-[var(--accent-text)] hover:underline"
                  >
                    {s.url}
                  </a>
                )}
                {s.verification_date && <div>Verified: {s.verification_date}</div>}
              </div>
            ))}
          </div>

          <div className="space-y-2 text-sm">
            <div className="font-medium">Subscription impact (OBSERVED disclaimers apply)</div>
            {impacts.length === 0 && <div className="text-[var(--muted)]">Not available</div>}
            {impacts.map((imp, idx) => (
              <div key={idx} className="border border-[var(--border)] rounded p-2 space-y-1">
                <div className="flex items-center justify-between">
                  <span>{imp.competitor ? labelFor(imp.competitor) : "Competitor"}</span>
                  <EvidenceBadge evidence={imp.evidence} />
                </div>
                <div>
                  Fraction used:{" "}
                  {imp.fraction_used == null || !Number.isFinite(imp.fraction_used)
                    ? "Not available"
                    : imp.fraction_used}
                </div>
                <div>
                  Windows equivalent:{" "}
                  {imp.windows_equivalent == null || !Number.isFinite(imp.windows_equivalent)
                    ? "Not available"
                    : imp.windows_equivalent}
                </div>
                {imp.notes && (
                  <div className="text-[var(--text-secondary)] text-xs">
                    {imp.evidence === "OBSERVED" ? "Observed (non-official): " : ""}
                    {imp.notes}
                  </div>
                )}
                {imp.evidence === "OBSERVED" && !imp.notes && (
                  <div className="text-[var(--text-secondary)] text-xs">
                    Observed (non-official) subscription behavior.
                  </div>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </Card>
  );
}
