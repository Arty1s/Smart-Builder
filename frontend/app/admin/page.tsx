"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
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
  const [error, setError] = useState<string | null>(null);

  const [pname, setPname] = useState("");
  const [purl, setPurl] = useState("");
  const [pkey, setPkey] = useState("");
  const [tier, setTier] = useState("BASIC");
  const [flagName, setFlagName] = useState("");
  const [flagEnabled, setFlagEnabled] = useState(true);
  const [orgId, setOrgId] = useState<number | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    setError(null);
    const safe = async <T,>(fn: () => Promise<T>, fallback: T) => {
      try { return await fn(); } catch (e) { setError(e instanceof Error ? e.message : "Request failed"); return fallback; }
    };
    setProviders(await safe(() => api.get<Provider[]>("/providers"), []));
    setModels(await safe(() => api.get<Model[]>("/models"), []));
    setEntitlement(await safe(() => api.get<Entitlement>("/admin/entitlements"), null));
    setHealth(await safe(() => api.get<{ status: string; db: string }>("/admin/health"), null));
    setReadyz(await safe(() => api.get<any>("/readyz"), null));
    setMetrics(await safe(() => api.get<any>("/metrics"), null));
    setAuditEvents(await safe(() => api.get<AuditEvent[]>("/admin/audit-events"), []));
    setFlags(await safe(() => api.get<Flag[]>("/admin/flags"), []));
    setBenchmarkResults(await safe(() => api.get<BenchmarkResult[]>("/admin/benchmark-results"), []));
    setUsers(await safe(() => api.get<any[]>("/admin/users"), []));
    setOrgs(await safe(() => api.get<any[]>("/admin/orgs"), []));
    setRoutingPolicies(await safe(() => api.get<any[]>("/admin/routing-policies"), []));
    const oid = user?.organization_id ?? null;
    setOrgId(oid);
    if (oid) {
      try { setOrgUsage(await api.get<any>(`/admin/orgs/${oid}/usage`)); } catch { setOrgUsage(null); }
    }
  };

  useEffect(() => {
    if (user) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  const createProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/providers", { name: pname, base_url: purl, api_key: pkey || undefined });
      setPname(""); setPurl(""); setPkey("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create provider");
    }
  };

  const testProvider = async (id: number) => {
    try {
      const res = await api.post<{ healthy: boolean; models_count: number }>(`/providers/${id}/test`);
      alert(`healthy=${res.healthy} models=${res.models_count}`);
    } catch (e) {
      alert(e instanceof Error ? e.message : "Test failed");
    }
  };

  const removeProvider = async (id: number) => {
    if (!window.confirm("Delete provider?")) return;
    try { await api.delete(`/providers/${id}`); load(); } catch (e) { setError(e instanceof Error ? e.message : "Delete failed"); }
  };

  const toggleModel = async (m: Model) => {
    try {
      await api.patch(`/models/${m.id}`, { is_enabled: !m.is_enabled });
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Update failed");
    }
  };

  const testModel = async (id: number) => {
    try {
      const res = await api.post<{ ok: boolean; latency_ms?: number }>(`/models/${id}/test`);
      alert(`ok=${res.ok} latency=${res.latency_ms}`);
    } catch (e) {
      alert(e instanceof Error ? e.message : "Test failed");
    }
  };

  const saveEntitlement = async () => {
    try {
      await api.put("/admin/entitlements", { tier, allowed_modes: tier === "BASIC" ? ["SINGLE"] : tier === "PRO" ? ["SINGLE", "SAME_MODEL_MULTI"] : ["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"] });
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    }
  };

  const saveFlag = async () => {
    try {
      await api.put("/admin/flags", { name: flagName, enabled: flagEnabled });
      setFlagName("");
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    }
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
  if (!user.is_admin) return <p className="text-sm text-red-400">Admin access required.</p>;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Admin</h1>
      {error && <div className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2">{error}</div>}

      <Card>
        <h2 className="font-semibold mb-2">System overview</h2>
        <div className="text-sm">admin/health: {health ? JSON.stringify(health) : "unavailable"}</div>
        <div className="text-sm">readyz: {readyz ? JSON.stringify(readyz) : "unavailable"}</div>
        <div className="text-sm">metrics: {metrics ? JSON.stringify(metrics) : "unavailable"}</div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Create provider</h2>
        <form onSubmit={createProvider} className="flex gap-2 flex-wrap">
          <Input placeholder="Name" value={pname} onChange={(e) => setPname(e.target.value)} />
          <Input placeholder="Base URL" value={purl} onChange={(e) => setPurl(e.target.value)} />
          <Input placeholder="API key (write-only)" value={pkey} onChange={(e) => setPkey(e.target.value)} />
          <Button type="submit">Add</Button>
        </form>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Providers</h2>
        {providers.length === 0 ? <EmptyState title="No providers" /> : providers.map((p) => (
          <div key={p.id} className="flex items-center justify-between border-b border-gray-800 py-2">
            <div className="text-sm">{p.name} ({p.kind}) enabled={String(p.is_enabled)} healthy={String(p.is_healthy)} mock={String(p.is_mock)}</div>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => testProvider(p.id)}>Test</Button>
              <Button variant="danger" onClick={() => removeProvider(p.id)}>Delete</Button>
            </div>
          </div>
        ))}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Model registry (enable/disable/test)</h2>
        {models.length === 0 ? <EmptyState title="No models" /> : models.map((m) => (
          <div key={m.id} className="flex items-center justify-between border-b border-gray-800 py-2">
            <div className="text-sm">{m.display_name || m.name} (enabled={String(m.is_enabled)}, verified={String(!!m.is_verified)})</div>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => toggleModel(m)}>{m.is_enabled ? "Disable" : "Enable"}</Button>
              <Button variant="secondary" onClick={() => testModel(m.id)}>Test</Button>
            </div>
          </div>
        ))}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Routing policies (read)</h2>
        {routingPolicies.length === 0 ? <EmptyState title="No routing policies" /> : routingPolicies.map((r, idx) => (
          <div key={idx} className="text-sm border-b border-gray-800 py-2">{JSON.stringify(r)}</div>
        ))}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Users</h2>
        {users.length === 0 ? <EmptyState title="No users" /> : users.map((u) => (
          <div key={u.id} className="text-sm border-b border-gray-800 py-2">{u.email} admin={String(u.is_admin)} org={u.organization_id}</div>
        ))}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Orgs</h2>
        {orgs.length === 0 ? <EmptyState title="No orgs" /> : orgs.map((o) => (
          <div key={o.id} className="text-sm border-b border-gray-800 py-2">{o.name} ({o.slug}) active={String(o.is_active)}</div>
        ))}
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
        {orgUsage ? <pre className="text-xs">{JSON.stringify(orgUsage, null, 2)}</pre> : <EmptyState title="No usage data" />}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Benchmark jobs + results</h2>
        <Button onClick={triggerBenchmark}>Trigger (default suite)</Button>
        {benchmarkResults.length === 0 ? <EmptyState title="No benchmark results" /> : benchmarkResults.map((r) => (
          <div key={r.id} className="text-sm border-b border-gray-800 py-2">
            result #{r.id} run={r.run_id} score={r.score ?? "n/a"} passed={String(r.passed)} latency={r.latency_ms ?? "n/a"}
          </div>
        ))}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Audit events</h2>
        {auditEvents.length === 0 ? <EmptyState title="No audit events" /> : auditEvents.slice(0, 20).map((e) => (
          <div key={e.id} className="text-sm border-b border-gray-800 py-2">
            {e.action} {e.resource_type || ""} {e.resource_id || ""}
          </div>
        ))}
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
        {flags.length === 0 ? <EmptyState title="No flags" /> : flags.map((f) => (
          <div key={f.name} className="text-sm border-b border-gray-800 py-2">
            {f.name} = {String(f.enabled)} ({f.source})
          </div>
        ))}
      </Card>
    </div>
  );
}