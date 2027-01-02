"use client";

import { useCallback, useEffect, useState } from "react";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import Badge from "@/components/ui/Badge";
import {
  getIntelligenceModels,
  getIntelligenceDecisions,
  getIntelligenceRankings,
  getIntelligencePolicies,
  updateIntelligencePolicy,
  getIntelligenceDiscovery,
  setModelLifecycle,
  getIntelligenceSummary,
  type IntelligenceModel,
  type IntelligenceDecision,
  type IntelligenceRanking,
  type IntelligencePolicy,
  type IntelligenceSummary,
} from "@/lib/intelligence";

const WEIGHT_KEYS = ["quality", "task_fit", "cost", "speed", "reliability", "availability", "uncertainty"];

function fmtNum(v: number | null | undefined, digits = 3): string {
  if (v === null || v === undefined) return "—";
  return Number(v).toFixed(digits);
}

function StatusChip({ status }: { status: string }) {
  const color =
    status === "active"
      ? "bg-[var(--success-bg)] text-[var(--success)]"
      : status === "degraded"
      ? "bg-[var(--warning-bg)] text-[var(--warning)]"
      : status === "disabled" || status === "deprecated"
      ? "bg-red-500/15 text-red-600"
      : "bg-[var(--panel-2)] text-[var(--text-secondary)]";
  return <span className={`px-2 py-0.5 rounded text-xs ${color}`}>{status}</span>;
}

export default function ModelIntelligence() {
  const [summary, setSummary] = useState<IntelligenceSummary | null>(null);
  const [models, setModels] = useState<IntelligenceModel[]>([]);
  const [discovery, setDiscovery] = useState<IntelligenceModel[]>([]);
  const [policies, setPolicies] = useState<IntelligencePolicy[]>([]);
  const [decisions, setDecisions] = useState<IntelligenceDecision[]>([]);
  const [rankings, setRankings] = useState<IntelligenceRanking[]>([]);
  const [selectedPolicy, setSelectedPolicy] = useState<number | null>(null);
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [thresholdsText, setThresholdsText] = useState<string>("");
  const [domain, setDomain] = useState("coding");
  const [policyName, setPolicyName] = useState("BALANCED");
  const [expanded, setExpanded] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, m, d, p, dec] = await Promise.all([
        getIntelligenceSummary(),
        getIntelligenceModels(),
        getIntelligenceDiscovery(),
        getIntelligencePolicies(),
        getIntelligenceDecisions(50),
      ]);
      setSummary(s);
      setModels(m);
      setDiscovery(d);
      setPolicies(p);
      setDecisions(dec);
      if (p.length && selectedPolicy === null) {
        setSelectedPolicy(p[0].id);
        const w = p[0].weights || {};
        const init: Record<string, number> = {};
        WEIGHT_KEYS.forEach((k) => {
          const v = w[k];
          init[k] = typeof v === "number" ? v : 0;
        });
        setWeights(init);
        setThresholdsText(JSON.stringify(p[0].thresholds || {}, null, 2));
        setPolicyName(p[0].profile || "BALANCED");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [selectedPolicy]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const onSelectPolicy = (id: number) => {
    const p = policies.find((x) => x.id === id);
    if (!p) return;
    setSelectedPolicy(id);
    const w = p.weights || {};
    const init: Record<string, number> = {};
    WEIGHT_KEYS.forEach((k) => {
      const v = w[k];
      init[k] = typeof v === "number" ? v : 0;
    });
    setWeights(init);
    setThresholdsText(JSON.stringify(p.thresholds || {}, null, 2));
    setPolicyName(p.profile || "BALANCED");
  };

  const savePolicy = async () => {
    if (selectedPolicy === null) return;
    setError(null);
    try {
      let thresholds: unknown = {};
      try {
        thresholds = thresholdsText.trim() ? JSON.parse(thresholdsText) : {};
      } catch {
        setError("Invalid thresholds JSON");
        return;
      }
      await updateIntelligencePolicy(selectedPolicy, { weights, thresholds });
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const refreshRankings = async () => {
    setError(null);
    try {
      const r = await getIntelligenceRankings(domain, policyName);
      setRankings(r);
    } catch (e) {
      // rankings may be 501
      setError(e instanceof Error ? e.message : String(e));
      setRankings([]);
    }
  };

  const doLifecycle = async (id: number, status: string) => {
    setError(null);
    try {
      await setModelLifecycle(id, status);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const pricingText = (m: IntelligenceModel) => {
    const p = m.pricing;
    const parts = [
      p.in !== null ? `in ${p.in}` : "in not published",
      p.out !== null ? `out ${p.out}` : "out not published",
      p.cached !== null ? `cached ${p.cached}` : "cached not published",
    ];
    return parts.join(" · ");
  };

  return (
    <div className="space-y-4">
      {error && (
        <div className="text-sm text-red-600 dark:text-red-400 bg-red-500/10 border border-red-500/30 rounded px-3 py-2">{error}</div>
      )}
      {loading && <div className="text-sm text-[var(--muted)]">Loading…</div>}

      {/* Summary cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Card>
          <div className="text-xs text-[var(--muted)]">Models</div>
          <div className="text-2xl font-semibold">{summary ? summary.models_total : "—"}</div>
          <div className="text-xs text-[var(--muted)]">
            {summary
              ? Object.entries(summary.models_by_status)
                  .map(([k, v]) => `${k}: ${v}`)
                  .join(", ") || "No data yet"
              : "No data yet"}
          </div>
        </Card>
        <Card>
          <div className="text-xs text-[var(--muted)]">Providers healthy</div>
          <div className="text-2xl font-semibold">
            {summary ? `${summary.providers.healthy}/${summary.providers.total}` : "—"}
          </div>
          <div className="text-xs text-[var(--muted)]">healthy / total</div>
        </Card>
        <Card>
          <div className="text-xs text-[var(--muted)]">Benchmark samples</div>
          <div className="text-2xl font-semibold">{summary ? summary.benchmark_samples : "—"}</div>
          <div className="text-xs text-[var(--muted)]">measured</div>
        </Card>
        <Card>
          <div className="text-xs text-[var(--muted)]">Decisions (7d)</div>
          <div className="text-2xl font-semibold">{summary ? summary.decisions_last_7d : "—"}</div>
          <div className="text-xs text-[var(--muted)]">last 7 days</div>
        </Card>
      </div>

      {/* Model table */}
      <Card>
        <h2 className="font-semibold mb-2">Models</h2>
        {models.length === 0 ? (
          <EmptyState title="No models" description="No data yet" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                  <th className="py-2">Provider</th>
                  <th className="py-2">Model</th>
                  <th className="py-2">Status</th>
                  <th className="py-2">Capabilities</th>
                  <th className="py-2">Context</th>
                  <th className="py-2">Pricing</th>
                  <th className="py-2">Benchmark</th>
                  <th className="py-2">Success rate</th>
                  <th className="py-2">Cost / success</th>
                </tr>
              </thead>
              <tbody>
                {models.map((m) => (
                  <tr key={m.id} className="border-b border-[var(--border)]">
                    <td className="py-2">{m.provider}</td>
                    <td className="py-2">{m.name}</td>
                    <td className="py-2">
                      <StatusChip status={m.status} />
                    </td>
                    <td className="py-2">
                      <div className="flex flex-wrap gap-1">
                        {m.capabilities.length === 0 ? (
                          <span className="text-[var(--muted)]">—</span>
                        ) : (
                          m.capabilities.map((c) => (
                            <Badge key={c}>{c}</Badge>
                          ))
                        )}
                      </div>
                    </td>
                    <td className="py-2">{m.context_window ?? "—"}</td>
                    <td className="py-2 text-xs">{pricingText(m)}</td>
                    <td className="py-2 text-xs">
                      {m.benchmark
                        ? Object.entries(m.benchmark)
                            .map(([d, s]) => `${d}: ${s === null ? "—" : Number(s).toFixed(3)}`)
                            .join(", ")
                        : "No data yet"}
                    </td>
                    <td className="py-2 text-xs">
                      {m.stats.n === 0
                        ? "No data yet"
                        : `${fmtNum(m.stats.success_rate)} (n=${m.stats.n}, conf=${fmtNum(m.stats.confidence)})`}
                    </td>
                    <td className="py-2 text-xs">
                      {m.stats.cost_per_success === null ? "—" : fmtNum(m.stats.cost_per_success)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Discovery queue */}
      <Card>
        <h2 className="font-semibold mb-2">Discovery queue</h2>
        {discovery.length === 0 ? (
          <EmptyState title="No discovered models" description="No data yet" />
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                <th className="py-2">Model</th>
                <th className="py-2">Provider</th>
                <th className="py-2">Status</th>
                <th className="py-2">Verified</th>
                <th className="py-2">Actions</th>
              </tr>
            </thead>
            <tbody>
              {discovery.map((m) => (
                <tr key={m.id} className="border-b border-[var(--border)]">
                  <td className="py-2">{m.name}</td>
                  <td className="py-2">{m.provider}</td>
                  <td className="py-2">
                    <StatusChip status={m.status} />
                  </td>
                  <td className="py-2">{m.verified ? "Yes" : "No"}</td>
                  <td className="py-2 flex gap-2">
                    <Button size="sm" variant="secondary" onClick={() => doLifecycle(m.id, "active")}>
                      Activate
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => doLifecycle(m.id, "deprecated")}>
                      Deprecate
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {/* Policy editor */}
      <Card>
        <h2 className="font-semibold mb-2">Policy editor</h2>
        {policies.length === 0 ? (
          <EmptyState title="No policies" description="No data yet" />
        ) : (
          <div className="space-y-3">
            <div className="flex gap-2 items-center flex-wrap">
              <label className="text-sm text-[var(--muted)]">Policy</label>
              <select
                className="border border-[var(--border)] rounded px-2 py-1 bg-[var(--panel)]"
                value={selectedPolicy ?? ""}
                onChange={(e) => onSelectPolicy(Number(e.target.value))}
              >
                {policies.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} (v{p.version ?? 0})
                  </option>
                ))}
              </select>
              {selectedPolicy !== null && (
                <span className="text-xs text-[var(--muted)]">
                  version: {policies.find((p) => p.id === selectedPolicy)?.version ?? 0}
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              {WEIGHT_KEYS.map((k) => (
                <div key={k} className="flex items-center gap-2">
                  <label className="w-28 text-sm">{k}</label>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.01}
                    value={weights[k] ?? 0}
                    onChange={(e) =>
                      setWeights((prev) => ({ ...prev, [k]: Number(e.target.value) }))
                    }
                    className="flex-1"
                  />
                  <span className="w-12 text-xs text-right">{(weights[k] ?? 0).toFixed(2)}</span>
                </div>
              ))}
            </div>
            <div>
              <label className="text-sm text-[var(--muted)]">Thresholds (JSON)</label>
              <textarea
                className="w-full border border-[var(--border)] rounded px-2 py-1 bg-[var(--panel)] text-xs font-mono"
                rows={4}
                value={thresholdsText}
                onChange={(e) => setThresholdsText(e.target.value)}
              />
            </div>
            <Button onClick={savePolicy}>Save</Button>
          </div>
        )}
      </Card>

      {/* Rankings */}
      <Card>
        <h2 className="font-semibold mb-2">Rankings</h2>
        <div className="flex gap-2 flex-wrap mb-3">
          <input
            className="border border-[var(--border)] rounded px-2 py-1 bg-[var(--panel)]"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="domain"
          />
          <select
            className="border border-[var(--border)] rounded px-2 py-1 bg-[var(--panel)]"
            value={policyName}
            onChange={(e) => setPolicyName(e.target.value)}
          >
            {["BALANCED", "ECONOMY", "QUALITY", "SPEED"].map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
          <Button variant="secondary" onClick={refreshRankings}>
            Refresh
          </Button>
        </div>
        {rankings.length === 0 ? (
          <EmptyState title="No rankings" description="No data yet" />
        ) : (
          <>
          {rankings[0]?.router_note ? (
            <p className="text-sm text-[var(--muted)] mb-2">{rankings[0].router_note}</p>
          ) : rankings[0]?.router_pick_model_id ? (
            <p className="text-sm text-[var(--muted)] mb-2">
              “Router pick” marks what production dispatch would select; row
              order is the ranking simulation.
            </p>
          ) : null}
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                <th className="py-2">Model</th>
                <th className="py-2">Score</th>
                <th className="py-2">Confidence</th>
                <th className="py-2">Expected cost</th>
                <th className="py-2">Expected latency (ms)</th>
              </tr>
            </thead>
            <tbody>
              {rankings.map((r, i) => (
                <tr key={i} className="border-b border-[var(--border)]">
                  <td className="py-2">
                    {r.name ?? r.model_id}
                    {r.is_router_pick ? (
                      <span className="ml-2 rounded bg-[var(--accent)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--on-accent)]">
                        ROUTER PICK
                      </span>
                    ) : r.is_ranking_pick ? (
                      <span className="ml-2 rounded border border-[var(--border)] px-1.5 py-0.5 text-[11px] text-[var(--muted)]">
                        SIMULATION #1
                      </span>
                    ) : null}
                  </td>
                  <td className="py-2">{fmtNum(r.score)}</td>
                  <td className="py-2">{fmtNum(r.confidence)}</td>
                  <td className="py-2">{r.expected_cost === null ? "—" : fmtNum(r.expected_cost)}</td>
                  <td className="py-2">{r.expected_latency_ms === null ? "—" : fmtNum(r.expected_latency_ms, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </>
        )}
      </Card>

      {/* Decision history */}
      <Card>
        <h2 className="font-semibold mb-2">Routing decision history</h2>
        {decisions.length === 0 ? (
          <EmptyState title="No decisions" description="No data yet" />
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                <th className="py-2">Execution</th>
                <th className="py-2">Mode</th>
                <th className="py-2">Profile</th>
                <th className="py-2">Strategy</th>
                <th className="py-2">Est. cost</th>
                <th className="py-2">Created</th>
                <th className="py-2">Rationale</th>
              </tr>
            </thead>
            <tbody>
              {decisions.map((d, i) => (
                <tr key={i} className="border-b border-[var(--border)]">
                  <td className="py-2">{d.execution_id ?? "—"}</td>
                  <td className="py-2">{d.mode ?? "—"}</td>
                  <td className="py-2">{d.profile ?? "—"}</td>
                  <td className="py-2">{d.strategy ?? "—"}</td>
                  <td className="py-2">{d.estimated_cost === null ? "—" : fmtNum(d.estimated_cost)}</td>
                  <td className="py-2 text-xs">{d.created_at ? new Date(d.created_at).toLocaleString() : "—"}</td>
                  <td className="py-2">
                    <button
                      className="text-[var(--accent)] text-xs underline"
                      onClick={() => setExpanded(expanded === i ? null : i)}
                    >
                      {expanded === i ? "hide" : "show"}
                    </button>
                    {expanded === i && (
                      <pre className="mt-1 text-xs whitespace-pre-wrap max-w-md">
                        {d.rationale || "—"}
                      </pre>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}