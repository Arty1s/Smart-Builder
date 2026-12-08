"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import type { Entitlement, Model, Provider } from "@/lib/types";

type AuditEvent = {
  id: number;
  action: string;
  resource_type?: string | null;
  resource_id?: string | null;
  details?: any;
  created_at?: string | null;
};

type Flag = { name: string; enabled: boolean; source?: string };

type BenchmarkResult = {
  id: number;
  run_id: number;
  score?: number | null;
  passed?: boolean | null;
  latency_ms?: number | null;
  cost_estimate?: number | null;
};

export default function AdminPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [providers, setProviders] = useState<Provider[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [health, setHealth] = useState<{ status: string; db: string } | null>(null);
  const [readyz, setReadyz] = useState<any>(null);
  const [metrics, setMetrics] = useState<any>(null);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [flags, setFlags] = useState<Flag[]>([]);
  const [benchmarkResults, setBenchmarkResults] = useState<BenchmarkResult[]>([]);
  const [orgUsage, setOrgUsage] = useState<any>(null);
  const [users, setUsers] = useState<any[]>([]);
  const [orgs, setOrgs] = useState<any[]>([]);
  const [routingPolicies, setRoutingPolicies] = useState<any[]>([]);

  const [pname, setPname] = useState("");
  const [purl, setPurl] = useState("");
  const [pkey, setPkey] = useState("");
  const [tier, setTier] = useState("BASIC");
  const [flagName, setFlagName] = useState("");
  const [flagEnabled, setFlagEnabled] = useState(true);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try { setProviders(await api.get<Provider[]>("/providers")); } catch { setProviders([]); }
    try { setModels(await api.get<Model[]>("/models")); } catch { setModels([]); }
    try { setEntitlement(await api.get<Entitlement>("/admin/entitlements")); } catch { setEntitlement(null); }
    try { setHealth(await api.get<{ status: string; db: string }>("/admin/health")); } catch { setHealth(null); }
    try { setReadyz(await api.get<any>("/readyz")); } catch { setReadyz(null); }
    try { setMetrics(await api.get<any>("/metrics")); } catch { setMetrics(null); }
    try { setAuditEvents(await api.get<AuditEvent[]>("/admin/audit-events")); } catch { setAuditEvents([]); }
    try { setFlags(await api.get<Flag[]>("/admin/flags")); } catch { setFlags([]); }
    try { setBenchmarkResults(await api.get<BenchmarkResult[]>("/admin/benchmark-results")); } catch { setBenchmarkResults([]); }
    try {
      if (user?.organization_id) setOrgUsage(await api.get<any>(`/admin/orgs/${user.organization_id}/usage`));
    } catch { setOrgUsage(null); }
    // users/orgs read: no dedicated endpoint -> empty state
    setUsers([]);
    setOrgs([]);
    // routing policies read: no dedicated endpoint -> empty state
    setRoutingPolicies([]);
  };

  useEffect(() => {
    if (user) load();
  }, [user]);

  const createProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.post("/providers", { name: pname, base_url: purl, api_key: pkey || undefined });
    setPname(""); setPurl(""); setPkey("");
    load();
  };

  const testProvider = async (id: number) => {
    const res = await api.post<{ healthy: boolean; models_count: number }>(`/providers/${id}/test`);
    alert(`healthy=${res.healthy} models=${res.models_count}`);
  };

  const testModel = async (id: number) => {
    const res = await api.post<{ ok: boolean; latency_ms?: number }>(`/models/${id}/test`);
    alert(`ok=${res.ok} latency=${res.latency_ms}`);
  };

  const saveEntitlement = async () => {
    await api.put("/admin/entitlements", { tier, allowed_modes: tier === "BASIC" ? ["SINGLE"] : tier === "PRO" ? ["SINGLE", "SAME_MODEL_MULTI"] : ["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"] });
    load();
  };

  const removeProvider = async (id: number) => {
    await api.delete(`/providers/${id}`);
    load();
  };

  const saveFlag = async () => {
    await api.put("/admin/flags", { name: flagName, enabled: flagEnabled });
    setFlagName("");
    load();
  };

  const triggerBenchmark = async () => {
    try {
      await api.post("/benchmarks/run", { suite_id: "default", model_ids: [], categories: ["math"] });
      load();
    } catch (e) {
      alert(e instanceof Error ? e.message : "Benchmark trigger failed");
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Admin</h1>

      <Card>
        <h2 className="font-semibold mb-2">Health</h2>
        <div className="text-sm">admin/health: {health ? JSON.stringify(health) : "unavailable"}</div>
        <div className="text-sm">readyz: {readyz ? JSON.stringify(readyz) : "unavailable"}</div>
        <div className="text-sm">metrics: {metrics ? "available" : "unavailable (endpoint gap)"}</div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Create provider (no secrets returned)</h2>
        <form onSubmit={createProvider} className="flex gap-2">
          <Input placeholder="Name" value={pname} onChange={(e) => setPname(e.target.value)} />
          <Input placeholder="Base URL" value={purl} onChange={(e) => setPurl(e.target.value)} />
          <Input placeholder="API key (write-only)" value={pkey} onChange={(e) => setPkey(e.target.value)} />
          <Button type="submit">Add</Button>
        </form>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Providers</h2>
        {providers.length ? providers.map((p) => (
          <div key={p.id} className="flex items-center justify-between border-b border-gray-800 py-2">
            <div className="text-sm">{p.name} ({p.kind}) enabled={String(p.is_enabled)} healthy={String(p.is_healthy)} mock={String(p.is_mock)}</div>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => testProvider(p.id)}>Test</Button>
              <Button variant="danger" onClick={() => removeProvider(p.id)}>Delete</Button>
            </div>
          </div>
        )) : <p className="text-sm text-gray-500">No providers.</p>}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Model registry</h2>
        {models.length ? models.map((m) => (
          <div key={m.id} className="flex items-center justify-between border-b border-gray-800 py-2">
            <div className="text-sm">{m.display_name || m.name}</div>
            <Button variant="secondary" onClick={() => testModel(m.id)}>Test</Button>
          </div>
        )) : <p className="text-sm text-gray-500">No models.</p>}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Routing policies (read)</h2>
        {routingPolicies.length ? routingPolicies.map((r, idx) => (
          <div key={idx} className="text-sm border-b border-gray-800 py-2">{JSON.stringify(r)}</div>
        )) : <p className="text-sm text-gray-500">No routing policy endpoint exposed (gap).</p>}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Users / Orgs (read)</h2>
        <div className="text-sm text-gray-500">Users: {users.length ? users.length : "no endpoint exposed (gap)"}</div>
        <div className="text-sm text-gray-500">Orgs: {orgs.length ? orgs.length : "no endpoint exposed (gap)"}</div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Entitlements</h2>
        <div className="flex gap-2 items-center">
          <select className="bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm" value={tier} onChange={(e) => setTier(e.target.value)}>
            <option value="BASIC">BASIC</option>
            <option value="PRO">PRO</option>
            <option value="ULTRA">ULTRA</option>
          </select>
          <Button onClick={saveEntitlement}>Save</Button>
        </div>
        <pre className="text-xs mt-2">{JSON.stringify(entitlement, null, 2)}</pre>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Usage / budgets</h2>
        {orgUsage ? (
          <pre className="text-xs">{JSON.stringify(orgUsage, null, 2)}</pre>
        ) : (
          <p className="text-sm text-gray-500">No usage data.</p>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Benchmark jobs + results</h2>
        <Button onClick={triggerBenchmark}>Trigger (default suite)</Button>
        {benchmarkResults.length ? benchmarkResults.map((r) => (
          <div key={r.id} className="text-sm border-b border-gray-800 py-2">
            result #{r.id} run={r.run_id} score={r.score ?? "n/a"} passed={String(r.passed)} latency={r.latency_ms ?? "n/a"}
          </div>
        )) : <p className="text-sm text-gray-500 mt-2">No benchmark results.</p>}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Audit events</h2>
        {auditEvents.length ? auditEvents.slice(0, 20).map((e) => (
          <div key={e.id} className="text-sm border-b border-gray-800 py-2">
            {e.action} {e.resource_type || ""} {e.resource_id || ""}
          </div>
        )) : <p className="text-sm text-gray-500">No audit events.</p>}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Feature flags</h2>
        <div className="flex gap-2 items-center mb-2">
          <Input placeholder="flag name" value={flagName} onChange={(e) => setFlagName(e.target.value)} />
          <select className="bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm" value={String(flagEnabled)} onChange={(e) => setFlagEnabled(e.target.value === "true")}>
            <option value="true">true</option>
            <option value="false">false</option>
          </select>
          <Button onClick={saveFlag}>Save</Button>
        </div>
        {flags.length ? flags.map((f) => (
          <div key={f.name} className="text-sm border-b border-gray-800 py-2">
            {f.name} = {String(f.enabled)} ({f.source})
          </div>
        )) : <p className="text-sm text-gray-500">No flags.</p>}
      </Card>
    </div>
  );
}
