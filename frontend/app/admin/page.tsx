"use client";

import PageHeader from "@/components/ui/PageHeader";
import { LineChart, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import ModelIntelligence from "@/components/admin/ModelIntelligence";
import ModelOnboarding from "@/components/admin/ModelOnboarding";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import Badge from "@/components/ui/Badge";
import Dialog from "@/components/ui/Dialog";
import type {
  Entitlement,
  MetricsSnapshot,
  Model,
  Provider,
  Execution,
  ProviderMetric,
  TraceSpan,
} from "@/lib/types";

type AuditEvent = {
  id: number;
  action: string;
  resource_type?: string | null;
  resource_id?: string | null;
  details?: Record<string, unknown> | null;
  user_id?: number | null;
  created_at?: string | null;
};

type Flag = { name: string; enabled: boolean; source?: string };

type BenchmarkResult = {
  id: number;
  run_id: number;
  case_id?: string | null;
  score?: number | null;
  passed?: boolean | null;
  latency_ms?: number | null;
  cost_estimate?: number | null;
  output?: string | null;
  error?: string | null;
};

type OrgUsage = {
  organization_id: number;
  spend?: { total_cost_usd?: number; input_tokens?: number; output_tokens?: number; cached_tokens?: number; record_count?: number };
  caps?: Record<string, unknown>;
  entitlements?: Entitlement[];
  usage_by_model?: Array<Record<string, unknown>>;
};

const TABS = [
  "Overview",
  "Providers",
  "Models",
  "Executions",
  "Benchmarks",
  "Observability",
  "Usage & budgets",
  "Audit",
  "Flags",
  "Organizations",
  "Intelligence",
] as const;

type Tab = (typeof TABS)[number];

function isForbidden(err: unknown): boolean {
  if (!err) return false;
  if (typeof err === "object" && err !== null && "status" in err) {
    const s = (err as { status?: number }).status;
    if (s === 403) return true;
  }
  const msg = err instanceof Error ? err.message : String(err);
  return /403|forbidden|admin required|permission/i.test(msg);
}

function Dot({ ok }: { ok: boolean }) {
  return (
    <span
      className={`inline-block h-2 w-2 rounded-full ${ok ? "bg-emerald-500" : "bg-red-500"}`}
      aria-label={ok ? "healthy" : "unhealthy"}
    />
  );
}

function fmtBool(v: unknown): string {
  return v ? "Yes" : "No";
}

function fmtDate(v?: string | null): string {
  if (!v) return "—";
  try {
    return new Date(v).toLocaleString();
  } catch {
    return String(v);
  }
}

function percentile(values: number[], fraction: number): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.ceil(fraction * sorted.length) - 1);
  return sorted[Math.max(0, index)];
}

function fmtMs(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(1)} ms`;
}

export default function AdminPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<Tab>("Overview");
  const [providers, setProviders] = useState<Provider[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [health, setHealth] = useState<{ status: string; db: string } | null>(null);
  const [readyz, setReadyz] = useState<{ status?: string; db?: string } | null>(null);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [flags, setFlags] = useState<Flag[]>([]);
  const [benchmarkResults, setBenchmarkResults] = useState<BenchmarkResult[]>([]);
  const [orgUsage, setOrgUsage] = useState<OrgUsage | null>(null);
  const [users, setUsers] = useState<any[]>([]);
  const [orgs, setOrgs] = useState<any[]>([]);
  const [routingPolicies, setRoutingPolicies] = useState<any[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [traces, setTraces] = useState<TraceSpan[]>([]);
  const [providerMetrics, setProviderMetrics] = useState<Record<string, ProviderMetric>>({});
  const [metrics, setMetrics] = useState<MetricsSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [dialogMsg, setDialogMsg] = useState<string | null>(null);
  const [confirmDeleteProvider, setConfirmDeleteProvider] = useState<number | null>(null);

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
    const safe = async <T,>(fn: () => Promise<T>, fallback: T): Promise<T> => {
      try {
        return await fn();
      } catch (e) {
        if (isForbidden(e)) setForbidden(true);
        setError(e instanceof Error ? e.message : "Request failed");
        return fallback;
      }
    };
    setProviders(await safe(() => api.get<Provider[]>("/providers"), []));
    setModels(await safe(() => api.get<Model[]>("/models"), []));
    setEntitlement(await safe(() => api.get<any>("/admin/entitlements").then((e) => (e && typeof e === "object" && !Array.isArray(e) ? e : null)), null));
    setHealth(await safe(() => api.get<any>("/admin/health").then((e) => (e && typeof e === "object" && !Array.isArray(e) ? e : null)), null));
    setReadyz(await safe(() => api.get<any>("/readyz").then((e) => (e && typeof e === "object" && !Array.isArray(e) ? e : null)), null));
    setAuditEvents(await safe(() => api.get<AuditEvent[]>("/admin/audit-events"), []));
    setFlags(await safe(() => api.get<Flag[]>("/admin/flags"), []));
    setBenchmarkResults(await safe(() => api.get<BenchmarkResult[]>("/admin/benchmark-results"), []));
    setUsers(await safe(() => api.get<any[]>("/admin/users"), []));
    setOrgs(await safe(() => api.get<any[]>("/admin/orgs"), []));
    setRoutingPolicies(await safe(() => api.get<any[]>("/admin/routing-policies"), []));
    setExecutions(await safe(() => api.get<Execution[]>("/executions"), []));
    setTraces(
      await safe(
        () =>
          api
            .get<{ traces?: TraceSpan[] }>("/metrics/traces?limit=200")
            .then((r) => (Array.isArray(r?.traces) ? r.traces : [])),
        []
      )
    );
    setProviderMetrics(
      await safe(
        () =>
          api
            .get<{ providers?: Record<string, ProviderMetric> }>("/metrics/providers")
            .then((r) => (r?.providers && typeof r.providers === "object" ? r.providers : {})),
        {}
      )
    );
    setMetrics(
      await safe(
        () =>
          api.get<MetricsSnapshot>("/metrics").then((m) =>
            m && typeof m === "object" && !Array.isArray(m) ? m : null
          ),
        null
      )
    );
    const oid = user?.organization_id ?? null;
    setOrgId(oid);
    if (oid) {
      try {
        const ou = await api.get<any>(`/admin/orgs/${oid}/usage`);
        setOrgUsage(ou && typeof ou === "object" && !Array.isArray(ou) ? ou : null);
      } catch (e) {
        if (isForbidden(e)) setForbidden(true);
        setOrgUsage(null);
      }
    }
  };

  useEffect(() => {
    if (user) {
      if (!user.is_admin) setForbidden(true);
      load();
    }
    // Depend on the id only: recreated user objects must not retrigger loads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  const createProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/providers", { name: pname, base_url: purl, api_key: pkey || undefined });
      setPname(""); setPurl(""); setPkey("");
      load();
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      setError(err instanceof Error ? err.message : "Failed to create provider");
    }
  };

  const testProvider = async (id: number) => {
    try {
      const res = await api.post<{ healthy: boolean; models_count: number }>(`/providers/${id}/test`);
      setDialogMsg(`healthy=${res.healthy} models=${res.models_count}`);
    } catch (e) {
      setDialogMsg(e instanceof Error ? e.message : "Test failed");
    }
  };

  const removeProvider = async (id: number) => {
    setConfirmDeleteProvider(id);
  };
  const confirmRemoveProvider = async () => {
    const id = confirmDeleteProvider;
    setConfirmDeleteProvider(null);
    if (id == null) return;
    try { await api.delete(`/providers/${id}`); load(); } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      setError(e instanceof Error ? e.message : "Delete failed");
    }
  };

  const toggleModel = async (m: Model) => {
    try {
      await api.patch(`/models/${m.id}`, { is_enabled: !m.is_enabled });
      load();
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      setError(e instanceof Error ? e.message : "Update failed");
    }
  };

  const testModel = async (id: number) => {
    try {
      const res = await api.post<{ ok: boolean; latency_ms?: number }>(`/models/${id}/test`);
      setDialogMsg(`ok=${res.ok} latency=${res.latency_ms}`);
    } catch (e) {
      setDialogMsg(e instanceof Error ? e.message : "Test failed");
    }
  };

  const saveEntitlement = async () => {
    try {
      await api.put("/admin/entitlements", { tier, allowed_modes: tier === "BASIC" ? ["SINGLE"] : tier === "PRO" ? ["SINGLE", "SAME_MODEL_MULTI"] : ["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"] });
      load();
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      setError(e instanceof Error ? e.message : "Save failed");
    }
  };

  const saveFlag = async () => {
    try {
      await api.put("/admin/flags", { name: flagName, enabled: flagEnabled });
      setFlagName("");
      load();
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      setError(e instanceof Error ? e.message : "Save failed");
    }
  };

  const toggleFlag = async (f: Flag) => {
    try {
      await api.put("/admin/flags", { name: f.name, enabled: !f.enabled });
      load();
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      setError(e instanceof Error ? e.message : "Save failed");
    }
  };

  const triggerBenchmark = async () => {
    try {
      await api.post("/benchmarks/run", { suite_id: "default", model_ids: [], categories: ["math"] });
      load();
    } catch (e) {
      setDialogMsg(e instanceof Error ? e.message : "Benchmark trigger failed");
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  if (forbidden) {
    return (
      <div className="space-y-4">
        <PageHeader title="Admin" icon={<ShieldCheck size={20} />} />
        <Card>
          <div className="text-sm text-red-600 dark:text-red-400">
            You do not have permission to view this area. Admin access required.
          </div>
        </Card>
      </div>
    );
  }

  const modelsForProvider = (pid: number) => models.filter((m) => m.provider_id === pid).length;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Admin"
        description="Providers, models, executions and the health of the platform."
        icon={<ShieldCheck size={20} />}
        actions={
          <Link href="/admin/analytics" className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] px-3 py-2 text-sm font-medium text-[var(--text)] hover:border-[var(--border-strong)] hover:bg-[var(--hover)]">
            <LineChart size={15} /> Platform analytics
          </Link>
        }
      />
    <div className="flex flex-col gap-6 md:flex-row md:gap-8">
      <nav className="flex shrink-0 gap-1 overflow-x-auto md:w-52 md:flex-col md:space-y-0.5" aria-label="Admin sections">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setActiveTab(t)}
            aria-current={activeTab === t ? "page" : undefined}
            className={`block whitespace-nowrap text-left px-3 py-2 rounded-[10px] text-sm md:w-full ${
              activeTab === t
                ? "bg-[var(--hover)] text-[var(--text)] font-medium"
                : "text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)]"
            }`}
          >
            {t}
          </button>
        ))}
      </nav>

      <div className="flex-1 space-y-4 min-w-0">
        {error && (
          <div className="text-sm text-red-600 dark:text-red-400 bg-red-500/10 border border-red-500/30 rounded px-3 py-2">{error}</div>
        )}

        {activeTab === "Overview" && (
          <div className="space-y-4">
            <Card>
              <h2 className="font-semibold mb-2">System overview</h2>
              <dl className="text-sm space-y-1">
                <div className="flex gap-2"><dt className="text-[var(--muted)]">Health:</dt><dd>{health?.status ?? "unavailable"} (db: {health?.db ?? "n/a"})</dd></div>
                <div className="flex gap-2"><dt className="text-[var(--muted)]">Readiness:</dt><dd>{readyz?.status ?? "unavailable"} (db: {readyz?.db ?? "n/a"})</dd></div>
                <div className="flex gap-2"><dt className="text-[var(--muted)]">Providers:</dt><dd>{providers.length}</dd></div>
                <div className="flex gap-2"><dt className="text-[var(--muted)]">Models:</dt><dd>{models.length}</dd></div>
                <div className="flex gap-2"><dt className="text-[var(--muted)]">Executions:</dt><dd>{executions.length}</dd></div>
              </dl>
            </Card>
            <Card>
              <h2 className="font-semibold mb-2">Create provider</h2>
              <form onSubmit={createProvider} className="flex gap-2 flex-wrap">
                <label htmlFor="pname" className="sr-only">Name</label>
                <Input id="pname" placeholder="Name" value={pname} onChange={(e) => setPname(e.target.value)} />
                <label htmlFor="purl" className="sr-only">Base URL</label>
                <Input id="purl" placeholder="Base URL" value={purl} onChange={(e) => setPurl(e.target.value)} />
                <label htmlFor="pkey" className="sr-only">API key</label>
                <Input id="pkey" placeholder="API key (write-only)" value={pkey} onChange={(e) => setPkey(e.target.value)} />
                <Button type="submit">Add</Button>
              </form>
            </Card>
          </div>
        )}

        {activeTab === "Providers" && (
          <Card>
            <h2 className="font-semibold mb-2">Providers</h2>
            {providers.length === 0 ? (
              <EmptyState title="No providers" />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                    <th className="py-2">Name</th>
                    <th className="py-2">Kind</th>
                    <th className="py-2">Status</th>
                    <th className="py-2">Enabled</th>
                    <th className="py-2">Mock</th>
                    <th className="py-2">Model count</th>
                    <th className="py-2">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {providers.map((p) => (
                    <tr key={p.id} className="border-b border-[var(--border)]">
                      <td className="py-2">{p.name}</td>
                      <td className="py-2">{p.kind}</td>
                      <td className="py-2">
                        <span className="inline-flex items-center gap-1.5">
                          <Dot ok={p.is_healthy} />
                          {p.is_healthy ? "Healthy" : "Unhealthy"}
                        </span>
                      </td>
                      <td className="py-2">{fmtBool(p.is_enabled)}</td>
                      <td className="py-2">{fmtBool(p.is_mock)}</td>
                      <td className="py-2">{modelsForProvider(p.id)}</td>
                      <td className="py-2 flex gap-2">
                        <Button variant="secondary" size="sm" onClick={() => testProvider(p.id)}>Test</Button>
                        <Button variant="danger" size="sm" onClick={() => removeProvider(p.id)}>Delete</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        )}

        {activeTab === "Models" && (
          <Card>
            <h2 className="font-semibold mb-2">Model registry</h2>
            {models.length === 0 ? (
              <EmptyState title="No models" />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                    <th className="py-2">Name</th>
                    <th className="py-2">Provider</th>
                    <th className="py-2">Enabled</th>
                    <th className="py-2">Verified</th>
                    <th className="py-2">Context</th>
                    <th className="py-2">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {models.map((m) => (
                    <tr key={m.id} className="border-b border-[var(--border)]">
                      <td className="py-2">{m.display_name || m.name}</td>
                      <td className="py-2">{m.provider_id}</td>
                      <td className="py-2">{fmtBool(m.is_enabled)}</td>
                      <td className="py-2">{fmtBool(m.is_verified)}</td>
                      <td className="py-2">{m.context_window ?? "—"}</td>
                      <td className="py-2 flex gap-2">
                        <Button variant="secondary" size="sm" onClick={() => toggleModel(m)}>
                          {m.is_enabled ? "Disable" : "Enable"}
                        </Button>
                        <Button variant="secondary" size="sm" onClick={() => testModel(m.id)}>Test</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        )}

        {activeTab === "Executions" && (
          <Card>
            <h2 className="font-semibold mb-2">Executions</h2>
            {executions.length === 0 ? (
              <EmptyState title="No executions" />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                    <th className="py-2">ID</th>
                    <th className="py-2">Status</th>
                    <th className="py-2">Mode</th>
                    <th className="py-2">Profile</th>
                    <th className="py-2">Cost</th>
                    <th className="py-2">Created</th>
                  </tr>
                </thead>
                <tbody>
                  {executions.map((e) => (
                    <tr key={e.id} className="border-b border-[var(--border)]">
                      <td className="py-2">{e.id}</td>
                      <td className="py-2">{e.status}</td>
                      <td className="py-2">{e.mode}</td>
                      <td className="py-2">{e.profile}</td>
                      <td className="py-2">{e.total_cost ?? "—"}</td>
                      <td className="py-2">{fmtDate(e.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        )}

        {activeTab === "Benchmarks" && (
          <div className="space-y-4">
            <Card>
              <div className="flex items-center justify-between mb-2">
                <h2 className="font-semibold">Benchmark results</h2>
                <Button size="sm" onClick={triggerBenchmark}>Trigger (default suite)</Button>
              </div>
              {benchmarkResults.length === 0 ? (
                <EmptyState title="No benchmark results" />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                      <th className="py-2">Run</th>
                      <th className="py-2">Case</th>
                      <th className="py-2">Score</th>
                      <th className="py-2">Passed</th>
                      <th className="py-2">Latency</th>
                      <th className="py-2">Cost</th>
                      <th className="py-2">Evidence</th>
                    </tr>
                  </thead>
                  <tbody>
                    {benchmarkResults.map((r) => (
                      <tr key={r.id} className="border-b border-[var(--border)]">
                        <td className="py-2">{r.run_id}</td>
                        <td className="py-2">{r.case_id ?? "—"}</td>
                        <td className="py-2">{r.score ?? "—"}</td>
                        <td className="py-2">{r.passed === null || r.passed === undefined ? "—" : r.passed ? "Pass" : "Fail"}</td>
                        <td className="py-2">{r.latency_ms ?? "—"} ms</td>
                        <td className="py-2">{r.cost_estimate ?? "—"}</td>
                        <td className="py-2">{r.error ? `Error: ${r.error}` : r.output ? String(r.output).slice(0, 60) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        )}

        {activeTab === "Observability" && (
          <div className="space-y-4">
            <div className="flex items-center gap-2 flex-wrap text-xs">
              <span className="text-[var(--muted)]">Storage backend:</span>
              <Badge variant={metrics?.storage?.ok ? "success" : "muted"}>
                {metrics?.storage?.backend || "unknown"}
              </Badge>
              {metrics?.storage?.detail && (
                <span className="text-[var(--muted)]">{metrics.storage.detail}</span>
              )}
              <span className="text-[var(--muted)] ml-3">Rate-limit backend:</span>
              <Badge variant="accent">{metrics?.ratelimit_backend || "unknown"}</Badge>
            </div>

            <Card>
              <h2 className="font-semibold mb-2">Traces</h2>
              <p className="text-xs text-[var(--muted)] mb-2">
                Recent spans from the in-memory buffer. Attributes are redacted server-side; no
                prompts or secrets are shown.
              </p>
              {traces.length === 0 ? (
                <EmptyState
                  title="No traces recorded"
                  description="Traces appear here after instrumented work runs."
                />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                      <th className="py-2">Kind</th><th className="py-2">Name</th>
                      <th className="py-2">Duration</th><th className="py-2">Status</th>
                      <th className="py-2">Time</th>
                    </tr>
                  </thead>
                  <tbody>
                    {traces.map((t, i) => (
                      <tr key={t.trace_id || i} className="border-b border-[var(--border)]">
                        <td className="py-2">{t.kind || "span"}</td>
                        <td className="py-2">{t.name}</td>
                        <td className="py-2">{fmtMs(t.duration_ms ?? null)}</td>
                        <td className="py-2">
                          <Badge variant={String(t.status).toLowerCase() === "ok" ? "success" : "danger"}>
                            {t.status || "unknown"}
                          </Badge>
                        </td>
                        <td className="py-2">
                          {t.started ? fmtDate(new Date(t.started * 1000).toISOString()) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>

            <Card>
              <h2 className="font-semibold mb-2">Provider metrics</h2>
              <p className="text-xs text-[var(--muted)] mb-2">
                Latency percentiles are computed from recent trace durations; request and failure
                counts come from the provider metrics endpoint.
              </p>
              {Object.keys(providerMetrics).length === 0 ? (
                <EmptyState
                  title="No provider metrics"
                  description="Provider calls appear here after a routed execution."
                />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                      <th className="py-2">Provider</th><th className="py-2">p50</th>
                      <th className="py-2">p95</th><th className="py-2">Avg (server)</th>
                      <th className="py-2">Requests</th><th className="py-2">Failures</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(providerMetrics).map(([name, p]) => {
                      const durations = traces
                        .filter((t) => String((t.attrs || {}).provider || "") === name)
                        .map((t) => Number(t.duration_ms ?? 0))
                        .filter((n) => Number.isFinite(n));
                      return (
                        <tr key={name} className="border-b border-[var(--border)]">
                          <td className="py-2">{name}</td>
                          <td className="py-2">{fmtMs(percentile(durations, 0.5))}</td>
                          <td className="py-2">{fmtMs(percentile(durations, 0.95))}</td>
                          <td className="py-2">{fmtMs(p.avg_latency_ms ?? null)}</td>
                          <td className="py-2">{p.requests ?? p.count ?? 0}</td>
                          <td className="py-2">{p.failures ?? p.errors ?? 0}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        )}

        {activeTab === "Usage & budgets" && (
          <div className="space-y-4">
            <Card>
              <h2 className="font-semibold mb-2">Entitlements</h2>
              <div className="flex gap-2 items-center mb-3">
                <select
                  className="bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm"
                  value={tier}
                  onChange={(e) => setTier(e.target.value)}
                >
                  <option value="BASIC">BASIC</option>
                  <option value="PRO">PRO</option>
                  <option value="ULTRA">ULTRA</option>
                </select>
                <Button onClick={saveEntitlement}>Save</Button>
              </div>
              {entitlement ? (
                <dl className="text-sm space-y-1">
                  <div className="flex gap-2"><dt className="text-[var(--muted)]">Tier:</dt><dd>{entitlement.tier}</dd></div>
                  <div className="flex gap-2"><dt className="text-[var(--muted)]">Allowed modes:</dt><dd>{entitlement.allowed_modes?.join(", ") ?? "none"}</dd></div>
                  <div className="flex gap-2"><dt className="text-[var(--muted)]">Limits:</dt><dd>{entitlement.limits ? Object.keys(entitlement.limits).join(", ") || "none" : "none"}</dd></div>
                </dl>
              ) : (
                <EmptyState title="No entitlement" />
              )}
            </Card>

            <Card>
              <h2 className="font-semibold mb-2">Usage / budgets</h2>
              {!orgUsage ? (
                <EmptyState title="No usage data" />
              ) : (
                <div className="space-y-3">
                  <dl className="text-sm space-y-1">
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Total cost:</dt><dd>{orgUsage.spend?.total_cost_usd ?? 0}</dd></div>
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Input tokens:</dt><dd>{orgUsage.spend?.input_tokens ?? 0}</dd></div>
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Output tokens:</dt><dd>{orgUsage.spend?.output_tokens ?? 0}</dd></div>
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Records:</dt><dd>{orgUsage.spend?.record_count ?? 0}</dd></div>
                  </dl>
                  {orgUsage.caps && Object.keys(orgUsage.caps).length > 0 && (
                    <div className="space-y-2">
                      <div className="text-xs text-[var(--muted)]">Budget caps</div>
                      {Object.entries(orgUsage.caps).map(([k, v]) => {
                        const used = Number(orgUsage.spend?.total_cost_usd ?? 0);
                        const cap = Number(v) || 0;
                        const pct = cap > 0 ? Math.min(100, (used / cap) * 100) : 0;
                        return (
                          <div key={k} className="text-sm">
                            <div className="flex justify-between">
                              <span>{k}</span>
                              <span>{used} / {String(v)}</span>
                            </div>
                            <div className="h-2 bg-[var(--bg)] rounded mt-1 overflow-hidden">
                              <div className="h-full bg-[var(--accent)]" style={{ width: `${pct}%` }} />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                  {orgUsage.usage_by_model && orgUsage.usage_by_model.length > 0 && (
                    <table className="w-full text-sm mt-2">
                      <thead>
                        <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                          <th className="py-2">Model</th>
                          <th className="py-2">Input</th>
                          <th className="py-2">Output</th>
                          <th className="py-2">Cost</th>
                        </tr>
                      </thead>
                      <tbody>
                        {orgUsage.usage_by_model.map((b, idx) => (
                          <tr key={idx} className="border-b border-[var(--border)]">
                            <td className="py-2">{String(b.model_id ?? "—")}</td>
                            <td className="py-2">{String(b.input_tokens ?? 0)}</td>
                            <td className="py-2">{String(b.output_tokens ?? 0)}</td>
                            <td className="py-2">{String(b.cost_usd ?? 0)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}
            </Card>
          </div>
        )}

        {activeTab === "Audit" && (
          <Card>
            <h2 className="font-semibold mb-2">Audit events</h2>
            {auditEvents.length === 0 ? (
              <EmptyState title="No audit events" />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                    <th className="py-2">Action</th>
                    <th className="py-2">Actor</th>
                    <th className="py-2">Resource</th>
                    <th className="py-2">Time</th>
                    <th className="py-2">Details</th>
                  </tr>
                </thead>
                <tbody>
                  {auditEvents.slice(0, 50).map((e) => (
                    <tr key={e.id} className="border-b border-[var(--border)] align-top">
                      <td className="py-2">{e.action}</td>
                      <td className="py-2">{e.user_id ?? "—"}</td>
                      <td className="py-2">{[e.resource_type, e.resource_id].filter(Boolean).join(" ") || "—"}</td>
                      <td className="py-2">{fmtDate(e.created_at)}</td>
                      <td className="py-2">
                        {e.details && typeof e.details === "object" ? (
                          <dl className="text-xs">
                            {Object.entries(e.details).map(([k, v]) => (
                              <div key={k} className="flex gap-1">
                                <dt className="text-[var(--muted)]">{k}:</dt>
                                <dd>{String(v)}</dd>
                              </div>
                            ))}
                          </dl>
                        ) : (
                          "—"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        )}

        {activeTab === "Flags" && (
          <Card>
            <h2 className="font-semibold mb-2">Feature flags</h2>
            <div className="flex gap-2 items-center mb-3 flex-wrap">
              <Input placeholder="flag name" value={flagName} onChange={(e) => setFlagName(e.target.value)} />
              <select
                className="bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm"
                value={String(flagEnabled)}
                onChange={(e) => setFlagEnabled(e.target.value === "true")}
              >
                <option value="true">true</option>
                <option value="false">false</option>
              </select>
              <Button onClick={saveFlag}>Save</Button>
            </div>
            {flags.length === 0 ? (
              <EmptyState title="No flags" />
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                    <th className="py-2">Name</th>
                    <th className="py-2">Enabled</th>
                    <th className="py-2">Source</th>
                    <th className="py-2">Toggle</th>
                  </tr>
                </thead>
                <tbody>
                  {flags.map((f) => (
                    <tr key={f.name} className="border-b border-[var(--border)]">
                      <td className="py-2">{f.name}</td>
                      <td className="py-2">{fmtBool(f.enabled)}</td>
                      <td className="py-2">{f.source ?? "—"}</td>
                      <td className="py-2">
                        <input
                          type="checkbox"
                          checked={f.enabled}
                          onChange={() => toggleFlag(f)}
                          aria-label={`Toggle ${f.name}`}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        )}

        {activeTab === "Organizations" && (
          <div className="space-y-4">
            <Card>
              <h2 className="font-semibold mb-2">Organizations</h2>
              {orgs.length === 0 ? (
                <EmptyState title="No organizations" />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                      <th className="py-2">Name</th>
                      <th className="py-2">Slug</th>
                      <th className="py-2">Active</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orgs.map((o) => (
                      <tr key={o.id} className="border-b border-[var(--border)]">
                        <td className="py-2">{o.name}</td>
                        <td className="py-2">{o.slug}</td>
                        <td className="py-2">{fmtBool(o.is_active)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <Card>
              <h2 className="font-semibold mb-2">Users</h2>
              {users.length === 0 ? (
                <EmptyState title="No users" />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                      <th className="py-2">Email</th>
                      <th className="py-2">Name</th>
                      <th className="py-2">Admin</th>
                      <th className="py-2">Active</th>
                      <th className="py-2">Organization</th>
                    </tr>
                  </thead>
                  <tbody>
                    {users.map((u) => (
                      <tr key={u.id} className="border-b border-[var(--border)]">
                        <td className="py-2">{u.email}</td>
                        <td className="py-2">{u.full_name ?? "—"}</td>
                        <td className="py-2">{fmtBool(u.is_admin)}</td>
                        <td className="py-2">{fmtBool(u.is_active)}</td>
                        <td className="py-2">{u.organization_id ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <Card>
              <h2 className="font-semibold mb-2">Routing policies</h2>
              {routingPolicies.length === 0 ? (
                <EmptyState title="No routing policies" />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                      <th className="py-2">Name</th>
                      <th className="py-2">Profile</th>
                      <th className="py-2">Default</th>
                      <th className="py-2">Active</th>
                    </tr>
                  </thead>
                  <tbody>
                    {routingPolicies.map((r, idx) => (
                      <tr key={idx} className="border-b border-[var(--border)]">
                        <td className="py-2">{r.name}</td>
                        <td className="py-2">{r.profile}</td>
                        <td className="py-2">{fmtBool(r.is_default)}</td>
                        <td className="py-2">{fmtBool(r.is_active)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        )}

        {activeTab === "Intelligence" && (
          <div className="space-y-4">
            <ModelOnboarding />
            <ModelIntelligence />
          </div>
        )}
      </div>
      <Dialog open={!!dialogMsg} onClose={() => setDialogMsg(null)} title="Result">
        {dialogMsg}
      </Dialog>
      <Dialog
        open={confirmDeleteProvider != null}
        onClose={() => setConfirmDeleteProvider(null)}
        title="Delete provider?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDeleteProvider(null)}>Cancel</Button>
            <Button variant="danger" onClick={confirmRemoveProvider}>Delete</Button>
          </>
        }
      >
        This action cannot be undone.
      </Dialog>
    </div>
    </div>
  );
}

