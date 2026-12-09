"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { getMonthlyReport } from "@/lib/costApi";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import type { Entitlement, Execution } from "@/lib/types";

type OrgUsage = {
  spend?: { total_cost_usd?: number; input_tokens?: number; output_tokens?: number; cached_tokens?: number; record_count?: number };
  usage_by_model?: Array<{ model_id: number; input_tokens?: number; output_tokens?: number; cost_usd?: number; records?: number }>;
};

function modeLabel(mode?: string | null): string {
  switch (mode) {
    case "SINGLE": return "Single-model";
    case "SAME_MODEL_MULTI": return "Collaborating agents";
    case "MULTI_MODEL_MULTI": return "Multi-model team";
    case "AUTO": return "Automatic";
    default: return mode || "Unknown";
  }
}

function countCompleted(executions: Execution[]): number {
  return executions.filter((e) => e.status === "COMPLETED").length;
}

function groupSpendByDay(executions: Execution[]): Array<{ day: string; value: number }> {
  const map = new Map<string, number>();
  for (const e of executions) {
    const day = e.created_at ? String(e.created_at).slice(0, 10) : "unknown";
    const cost = typeof e.total_cost === "number" ? e.total_cost : 0;
    map.set(day, (map.get(day) || 0) + cost);
  }
  return Array.from(map.entries())
    .map(([day, value]) => ({ day, value }))
    .sort((a, b) => a.day.localeCompare(b.day));
}

export default function DashboardPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [month, setMonth] = useState<string>(new Date().toISOString().slice(0, 7));
  const [monthly, setMonthly] = useState<any>(null);
  const [monthlyError, setMonthlyError] = useState<string | null>(null);
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [limits, setLimits] = useState<Record<string, unknown> | null>(null);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [orgUsage, setOrgUsage] = useState<OrgUsage | null>(null);
  const [loadingData, setLoadingData] = useState(false);

  const [latencyAvg, setLatencyAvg] = useState<number | null>(null);
  const [verificationCount, setVerificationCount] = useState(0);
  const [escalationCount, setEscalationCount] = useState(0);
  const [latencyLoading, setLatencyLoading] = useState(false);
  const [latencyFetched, setLatencyFetched] = useState(false);
  const [latencySampleSize, setLatencySampleSize] = useState(0);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async (m: string) => {
    if (!user) return;
    setLoadingData(true);
    setMonthlyError(null);
    try { setEntitlement(await api.get<Entitlement>("/admin/entitlements")); } catch { setEntitlement(null); }
    try {
      const r = await api.get<{ limits: Record<string, unknown> }>("/admin/limits");
      setLimits(r?.limits ?? null);
    } catch { setLimits(null); }
    try { setExecutions(await api.get<Execution[]>("/executions")); } catch { setExecutions([]); }
    try { setMonthly(await getMonthlyReport(m)); } catch (e) { setMonthly(null); setMonthlyError(e instanceof Error ? e.message : "No monthly data"); }
    if (user.organization_id) {
      try { setOrgUsage(await api.get<OrgUsage>(`/admin/orgs/${user.organization_id}/usage`)); } catch { setOrgUsage(null); }
    }
    // reset deferred stats; no per-execution fan-out on load
    setLatencyAvg(null);
    setVerificationCount(0);
    setEscalationCount(0);
    setLatencyFetched(false);
    setLatencySampleSize(0);
    setLoadingData(false);
  };

  const loadLatencyStats = async () => {
    setLatencyLoading(true);
    try {
      const recent = executions.slice(0, 5);
      let latSum = 0, latN = 0, v = 0, eCount = 0;
      for (const ex of recent) {
        try {
          let events: any[] = [];
          try {
            events = await api.get<any[]>(`/executions/${ex.id}/events/list`);
          } catch {
            events = [];
          }
          for (const ev of events || []) {
            const t = String(ev.event_type || "").toLowerCase();
            if (t.includes("verif")) v += 1;
            if (t.includes("escalat")) eCount += 1;
            const payload = ev.payload || {};
            const l = payload.latency_ms ?? payload.latency;
            if (typeof l === "number") { latSum += l; latN += 1; }
          }
        } catch {}
      }
      setLatencyAvg(latN ? latSum / latN : null);
      setVerificationCount(v);
      setEscalationCount(eCount);
      setLatencySampleSize(recent.length);
    } finally {
      setLatencyLoading(false);
      setLatencyFetched(true);
    }
  };

  useEffect(() => {
    if (user) load(month);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const spend = orgUsage?.spend;
  const byModel = orgUsage?.usage_by_model || [];
  const budget = (limits?.budget as number) ?? null;
  const totalCost = spend?.total_cost_usd ?? monthly?.total_cost_usd ?? 0;
  const budgetRemaining = budget !== null ? budget - (totalCost || 0) : null;

  const strategies = executions.reduce<Record<string, number>>((acc, e) => {
    const key = modeLabel(e.mode);
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, {});

  const modelsUsed = Array.isArray(monthly?.models_used) ? monthly.models_used : [];

  const spendSeries = groupSpendByDay(executions);
  const spendMax = Math.max(...spendSeries.map((s: { day: string; value: number }) => s.value), 0);

  const modelMixItems = byModel.length
    ? byModel.map((b: { model_id: number; cost_usd?: number; records?: number }) => ({ label: `model #${b.model_id}`, value: b.cost_usd ?? b.records ?? 0 }))
    : modelsUsed.map((m: unknown) => ({ label: String(m), value: 1 }));
  const modelTotal = modelMixItems.reduce((s: number, x: { label: string; value: number }) => s + (Number.isFinite(x.value) ? x.value : 0), 0);

  const savings = monthly?.savings_vs_reference;
  const hasSavings = savings != null && (typeof savings !== "object" || Object.keys(savings as any).length > 0) && (!Array.isArray(savings) || savings.length > 0);

  const simulatedMonthly = Boolean(monthly?.is_demo);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Usage dashboard</h1>

      <Card className="space-y-3">
        <h2 className="font-semibold">Period</h2>
        <div className="flex items-end gap-3">
          <div className="flex-1">
            <label className="text-sm text-[var(--text-secondary)]">Month (YYYY-MM)</label>
            <Input value={month} onChange={(e) => setMonth(e.target.value)} />
          </div>
          <Button onClick={() => load(month)} disabled={loadingData}>
            {loadingData ? "Loading..." : "Load"}
          </Button>
        </div>
        {monthlyError && <div className="text-sm text-red-600 dark:text-red-400">{monthlyError}</div>}
      </Card>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <Card>
          <div className="text-xs text-[var(--text-secondary)]">Tasks completed</div>
          <div className="text-xl font-semibold">{monthly?.tasks_completed ?? countCompleted(executions)}</div>
        </Card>
        <Card>
          <div className="text-xs text-[var(--text-secondary)]">Total spend (USD)</div>
          <div className="text-xl font-semibold">{Number(totalCost || 0).toFixed(4)}</div>
          {simulatedMonthly && <div className="text-xs text-amber-600 dark:text-amber-400">Simulated â€” mock execution, not real spend</div>}
        </Card>
        <Card>
          <div className="text-xs text-[var(--text-secondary)]">Tokens (in/out)</div>
          <div className="text-xl font-semibold">{spend?.input_tokens ?? 0} / {spend?.output_tokens ?? 0}</div>
        </Card>
        <Card>
          <div className="text-xs text-[var(--text-secondary)]">Budget remaining</div>
          <div className="text-xl font-semibold">{budgetRemaining !== null ? budgetRemaining.toFixed(4) : "n/a"}</div>
        </Card>
      </div>

      <Card>
        <h2 className="font-semibold mb-2">Spend over time</h2>
        {spendSeries.length === 0 || spendMax <= 0 ? (
          <EmptyState title="No spend data" description="Executions with cost will appear here." />
        ) : (
          <svg width="100%" height="160" viewBox={`0 0 ${Math.max(spendSeries.length * 24, 100)} 160`} className="w-full">
            {spendSeries.map((s: { day: string; value: number }, i: number) => {
              const h = spendMax > 0 ? (s.value / spendMax) * 120 : 0;
              return (
                <g key={s.day}>
                  <rect x={i * 24 + 4} y={140 - h} width={16} height={h} fill="#2f4bff" />
                  <text x={i * 24 + 12} y={155} textAnchor="middle" className="fill-gray-400 text-[8px]">{s.day.slice(5)}</text>
                </g>
              );
            })}
          </svg>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Model distribution</h2>
        {modelTotal <= 0 ? (
          <EmptyState title="No model usage data" />
        ) : (
          <div className="flex items-center gap-4">
            <svg width="140" height="140" viewBox="0 0 140 140" className="shrink-0">
              <circle cx="70" cy="70" r="52" fill="none" stroke="#1f2937" strokeWidth="18" />
              {(() => {
                const circ = 2 * Math.PI * 52;
                let off = 0;
                return modelMixItems.map((it: { label: string; value: number }, i: number) => {
                  const v = Number.isFinite(it.value) ? it.value : 0;
                  const frac = modelTotal > 0 ? v / modelTotal : 0;
                  const dash = frac * circ;
                  const el = (
                    <circle
                      key={i}
                      cx="70"
                      cy="70"
                      r="52"
                      fill="none"
                      stroke={["#6366f1", "#22c55e", "#f59e0b", "#ec4899", "#06b6d4"][i % 5]}
                      strokeWidth="18"
                      strokeDasharray={`${dash} ${circ - dash}`}
                      strokeDashoffset={-off}
                      transform="rotate(-90 70 70)"
                    />
                  );
                  off += dash;
                  return el;
                });
              })()}
            </svg>
            <ul className="text-xs space-y-1">
              {modelMixItems.map((it: { label: string; value: number }, i: number) => (
                <li key={i} className="flex items-center gap-2">
                  <span className="inline-block w-3 h-3 rounded-sm" style={{ backgroundColor: ["#6366f1", "#22c55e", "#f59e0b", "#ec4899", "#06b6d4"][i % 5] }} />
                  <span>{it.label} ({it.value})</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Strategies / modes</h2>
        {Object.keys(strategies).length === 0 ? (
          <EmptyState title="No executions yet" />
        ) : (
          <ul className="text-sm space-y-1">
            {Object.entries(strategies).map(([k, v]) => <li key={k}>{k}: {v}</li>)}
          </ul>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Latency &amp; verification/escalation</h2>
        <div className="text-sm space-y-1">
          <div>Avg latency (ms, from events): {latencyAvg !== null ? latencyAvg.toFixed(1) : "n/a"} {latencyFetched && <span className="text-xs text-[var(--muted)]">(sample {latencySampleSize})</span>}</div>
          <div>Verification events: {verificationCount}</div>
          <div>Escalation events: {escalationCount}</div>
          {latencyAvg !== null && (
            <svg width="100%" height="24" viewBox="0 0 200 24" className="w-full">
              <rect x="0" y="8" width={Math.min(200, latencyAvg / 5)} height="8" fill="#2f4bff" />
            </svg>
          )}
          {latencyAvg === null && !latencyFetched && (
            <p className="text-xs text-[var(--muted)]">Computed from a bounded sample of recent executions; not loaded by default.</p>
          )}
          <Button variant="secondary" onClick={loadLatencyStats} disabled={latencyLoading || executions.length === 0}>
            {latencyLoading ? "Loading..." : latencyFetched ? "Recompute stats" : "Load latency & verification stats"}
          </Button>
        </div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Savings</h2>
        {hasSavings ? (
          <div className="text-sm space-y-1">
            {typeof savings === "number" ? (
              <div>{Number(savings).toFixed(4)}</div>
            ) : Array.isArray(savings) ? (
              <ul className="space-y-1">
                {savings.map((item: any, idx: number) => (
                  <li key={idx}>{typeof item === "object" ? `${item.competitor ?? idx}: ${item.amount ?? item.value ?? ""}` : String(item)}</li>
                ))}
              </ul>
            ) : (
              <ul className="space-y-1">
                {Object.entries(savings as Record<string, unknown>).map(([k, val]) => (
                  <li key={k}>{k}: {typeof val === "number" ? Number(val).toFixed(4) : String(val)}</li>
                ))}
              </ul>
            )}
            {monthly?.is_demo ? <div className="text-xs text-amber-400">Illustrative/demo data tagged by backend.</div> : null}
          </div>
        ) : (
          <p className="text-sm text-[var(--muted)]">No defined baseline; savings not computed (no illustrative figures shown).</p>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Task history</h2>
        {executions.length === 0 ? (
          <EmptyState title="No tasks yet" mascot />
        ) : (
          <div className="space-y-2">
            {executions.slice(0, 30).map((e) => (
              <div key={e.id} className="border-b border-[var(--border)] py-2 text-sm">
                #{e.id} {e.status} {modeLabel(e.mode)} {e.profile} cost={e.total_cost ?? "n/a"} {e.created_at ? new Date(e.created_at).toLocaleString() : ""}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}


