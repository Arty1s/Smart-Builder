"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { getMonthlyReport } from "@/lib/costApi";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import type { Entitlement, Execution } from "@/lib/types";

type Limits = { limits?: Record<string, unknown> };

export default function DashboardPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [month, setMonth] = useState<string>(new Date().toISOString().slice(0, 7));
  const [monthly, setMonthly] = useState<any>(null);
  const [monthlyError, setMonthlyError] = useState<string | null>(null);
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [loadingData, setLoadingData] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async (m: string) => {
    if (!user) return;
    setLoadingData(true);
    setMonthlyError(null);
    try {
      setEntitlement(await api.get<Entitlement>("/admin/entitlements"));
    } catch {
      setEntitlement(null);
    }
    try {
      setLimits(await api.get<Limits>("/admin/limits"));
    } catch {
      setLimits(null);
    }
    try {
      setExecutions(await api.get<Execution[]>("/executions"));
    } catch {
      setExecutions([]);
    }
    try {
      const r = await getMonthlyReport(m);
      setMonthly(r);
    } catch (e) {
      setMonthly(null);
      setMonthlyError(e instanceof Error ? e.message : "No monthly data");
    } finally {
      setLoadingData(false);
    }
  };

  useEffect(() => {
    if (user) load(month);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const modelsUsed = Array.isArray(monthly?.models_used) ? monthly.models_used : [];

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Dashboard</h1>

      <Card className="space-y-3">
        <h2 className="font-semibold">Usage &amp; spend (monthly)</h2>
        <div className="flex items-end gap-3">
          <div className="flex-1">
            <label className="text-sm text-gray-400">Month (YYYY-MM)</label>
            <Input value={month} onChange={(e) => setMonth(e.target.value)} />
          </div>
          <Button onClick={() => load(month)} disabled={loadingData}>
            {loadingData ? "Loading..." : "Load"}
          </Button>
        </div>
        {monthly ? (
          <div className="text-sm space-y-1">
            <div>Tasks completed: {monthly.tasks_completed ?? 0}</div>
            <div>Total cost (USD): {monthly.total_cost_usd ?? "n/a"}</div>
            <div>Models used: {modelsUsed.length ? modelsUsed.map((m: any) => String(m)).join(", ") : "none"}</div>
          </div>
        ) : (
          <p className="text-sm text-gray-500">{monthlyError || "No monthly report data."}</p>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Model utilization</h2>
        {modelsUsed.length ? (
          <ul className="text-sm space-y-1">
            {modelsUsed.map((m: any, idx: number) => (
              <li key={idx}>{String(m)}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-gray-500">No model utilization data.</p>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Limits &amp; entitlements</h2>
        <div className="text-sm space-y-1">
          <div>Tier: {entitlement?.tier ?? "unknown"}</div>
          <div>Allowed modes: {entitlement?.allowed_modes?.join(", ") ?? "none"}</div>
          <pre className="text-xs mt-2">{JSON.stringify(limits?.limits ?? {}, null, 2)}</pre>
        </div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Task history</h2>
        {executions.length ? (
          <div className="space-y-2">
            {executions.slice(0, 20).map((e) => (
              <div key={e.id} className="border-b border-gray-800 py-2 text-sm">
                #{e.id} {e.status} {e.mode} cost={e.total_cost ?? "n/a"}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm text-gray-500">No tasks yet.</p>
        )}
      </Card>
    </div>
  );
}
