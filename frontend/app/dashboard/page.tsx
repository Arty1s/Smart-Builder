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
    // best-effort latency + verification/escalation from events
    try {
      const recent = (await api.get<Execution[]>("/executions")).slice(0, 10);
      let latSum = 0, latN = 0, v = 0, eCount = 0;
      for (const ex of recent) {
        try {
          const events = await api.get<any[]>(`/executions/${ex.id}/events`);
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
    } catch {}
    setLoadingData(false);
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
    const key = e.mode || "unknown";
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, {});

  const modelsUsed = Array.isArray(monthly?.models_used) ? monthly.models_used : [];

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Usage dashboard</h1>

      <Card className="space-y-3">
        <h2 className="font-semibold">Period</h2>
        <div className="flex items-end gap-3">
          <div className="flex-1">
            <label className="text-sm text-gray-400">Month (YYYY-MM)</label>
            <Input value={month} onChange={(e) => setMonth(e.target.value)} />
          </div>
          <Button onClick={() => load(month)} disabled={loadingData}>
            {loadingData ? "Loading..." : "Load"}
          </Button>
        </div>
      </Card>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <Card>
          <div className="text-xs text-gray-400">Tasks completed</div>
          <div className="text-xl font-semibold">{monthly?.tasks_completed ?? executions.length}</div>
        </Card>
        <Card>
          <div className="text-xs text-gray-400">Total spend (USD)</div>
          <div className="text-xl font-semibold">{Number(totalCost || 0).toFixed(4)}</div>
        </Card>
        <Card>
          <div className="text-xs text-gray-400">Tokens (in/out)</div>
          <div className="text-xl font-semibold">{spend?.input_tokens ?? 0} / {spend?.output_tokens ?? 0}</div>
        </Card>
        <Card>
          <div className="text-xs text-gray-400">Budget remaining</div>
          <div className="text-xl font-semibold">{budgetRemaining !== null ? budgetRemaining.toFixed(4) : "n/a"}</div>
        </Card>
      </div>

      <Card>
        <h2 className="font-semibold mb-2">Model distribution</h2>
        {byModel.length === 0 && modelsUsed.length === 0 ? (
          <EmptyState title="No model usage data" />
        ) : byModel.length ? (
          <ul className="text-sm space-y-1">
            {byModel.map((b, idx) => (
              <li key={idx}>
                model #{b.model_id}: in {b.input_tokens ?? 0} out {b.output_tokens ?? 0} cost ${Number(b.cost_usd || 0).toFixed(4)} ({b.records ?? 0} records)
              </li>
            ))}
          </ul>
        ) : (
          <ul className="text-sm space-y-1">
            {modelsUsed.map((m: any, idx: number) => <li key={idx}>{String(m)}</li>)}
          </ul>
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
          <div>Avg latency (ms, from events): {latencyAvg !== null ? latencyAvg.toFixed(1) : "n/a"}</div>
          <div>Verification events: {verificationCount}</div>
          <div>Escalation events: {escalationCount}</div>
          <p className="text-xs text-gray-500">Computed from recent execution events where present; not all runs emit latency.</p>
        </div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Savings</h2>
        {monthly?.savings_vs_reference ? (
          <div className="text-sm">
            <div>{JSON.stringify(monthly.savings_vs_reference)}</div>
            {monthly?.is_demo ? <div className="text-xs text-amber-400">Illustrative/demo data tagged by backend.</div> : null}
          </div>
        ) : (
          <p className="text-sm text-gray-500">No defined baseline; savings not computed (no illustrative figures shown).</p>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Task history</h2>
        {executions.length === 0 ? (
          <EmptyState title="No tasks yet" />
        ) : (
          <div className="space-y-2">
            {executions.slice(0, 30).map((e) => (
              <div key={e.id} className="border-b border-gray-800 py-2 text-sm">
                #{e.id} {e.status} {e.mode} {e.profile} cost={e.total_cost ?? "n/a"} {e.created_at ? new Date(e.created_at).toLocaleString() : ""}
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}