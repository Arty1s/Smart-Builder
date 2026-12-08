"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import EvidenceBadge from "@/components/efficiency/EvidenceBadge";
import type { Model, Provider } from "@/lib/types";

function evidenceFor(value: unknown, verified?: boolean): string {
  if (value === null || value === undefined || value === false || value === "") return "UNKNOWN";
  return verified ? "MEASURED" : "DECLARED";
}

export default function ModelsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [models, setModels] = useState<Model[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [q, setQ] = useState("");
  const [providerFilter, setProviderFilter] = useState<string>("all");
  const [capFilter, setCapFilter] = useState<string>("all");
  const [compare, setCompare] = useState<number[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try {
      const [ms, ps] = await Promise.all([
        api.get<Model[]>("/models"),
        api.get<Provider[]>("/providers"),
      ]);
      setModels(ms || []);
      setProviders(ps || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load models");
    }
  };

  useEffect(() => {
    if (user) load();
  }, [user]);

  const providerName = (id: number) => providers.find((p) => p.id === id)?.name ?? `#${id}`;
  const providerHealthy = (id: number) => providers.find((p) => p.id === id)?.is_healthy ?? false;

  const filtered = models.filter((m) => {
    if (q && !`${m.display_name || m.name} ${m.name}`.toLowerCase().includes(q.toLowerCase())) return false;
    if (providerFilter !== "all" && String(m.provider_id) !== providerFilter) return false;
    if (capFilter === "tools" && !m.supports_tools) return false;
    if (capFilter === "vision" && !m.supports_vision) return false;
    if (capFilter === "longctx" && !(m.context_window && m.context_window >= 100000)) return false;
    return true;
  });

  const toggleCompare = (id: number) => {
    setCompare((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= 3) return prev;
      return [...prev, id];
    });
  };

  const comparedModels = compare.map((id) => models.find((m) => m.id === id)).filter(Boolean) as Model[];

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Model explorer</h1>
      {error && <div className="text-sm text-red-400">{error}</div>}

      <Card className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Input placeholder="Search models..." value={q} onChange={(e) => setQ(e.target.value)} className="flex-1 min-w-[200px]" />
          <select
            className="bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm"
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
          >
            <option value="all">All providers</option>
            {providers.map((p) => (
              <option key={p.id} value={String(p.id)}>{p.name}</option>
            ))}
          </select>
          <select
            className="bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm"
            value={capFilter}
            onChange={(e) => setCapFilter(e.target.value)}
          >
            <option value="all">All capabilities</option>
            <option value="tools">Tools</option>
            <option value="vision">Vision</option>
            <option value="longctx">Long context (≥100k)</option>
          </select>
        </div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Catalog ({filtered.length})</h2>
        {filtered.length === 0 ? (
          <EmptyState title="No models match" description="Try different filters or register models in the admin panel." />
        ) : (
          <div className="space-y-2">
            {filtered.map((m) => (
              <div key={m.id} className="flex items-center justify-between border-b border-gray-800 py-2 text-sm">
                <div>
                  <div className="font-medium">{m.display_name || m.name}</div>
                  <div className="text-xs text-gray-400">
                    {providerName(m.provider_id)} · ctx {m.context_window ?? "n/a"} · tools {String(!!m.supports_tools)} · vision {String(!!m.supports_vision)}
                  </div>
                  <div className="flex gap-1 mt-1">
                    <EvidenceBadge evidence={evidenceFor(m.context_window, m.is_verified)} />
                    <span className="text-[10px] text-gray-500">context</span>
                    <EvidenceBadge evidence={m.supports_tools ? evidenceFor(true, m.is_verified) : "UNKNOWN"} />
                    <span className="text-[10px] text-gray-500">tools</span>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`text-xs ${m.is_enabled && providerHealthy(m.provider_id) ? "text-emerald-400" : "text-gray-500"}`}>
                    {m.is_enabled && providerHealthy(m.provider_id) ? "available" : "unavailable"}
                  </span>
                  <label className="text-xs text-gray-400">
                    <input
                      type="checkbox"
                      checked={compare.includes(m.id)}
                      onChange={() => toggleCompare(m.id)}
                      className="mr-1"
                    />
                    compare
                  </label>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Compare ({comparedModels.length}/3)</h2>
        {comparedModels.length < 2 ? (
          <EmptyState title="Select 2-3 models to compare" description="Use the compare checkboxes above." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-gray-400">
                  <th className="py-2">Attribute</th>
                  {comparedModels.map((m) => (
                    <th key={m.id}>{m.display_name || m.name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[
                  ["Provider", (m: Model) => providerName(m.provider_id)],
                  ["Available", (m: Model) => (m.is_enabled && providerHealthy(m.provider_id) ? "yes" : "no")],
                  ["Context window", (m: Model) => m.context_window ?? "n/a"],
                  ["Max output", (m: Model) => m.max_output_tokens ?? "n/a"],
                  ["Tools", (m: Model) => String(!!m.supports_tools)],
                  ["Vision", (m: Model) => String(!!m.supports_vision)],
                  ["Pricing", (m: Model) => "not exposed (unknown)"],
                ].map(([label, fn]) => (
                  <tr key={String(label)} className="border-t border-gray-800">
                    <td className="py-2 font-medium">{String(label)}</td>
                    {comparedModels.map((m) => (
                      <td key={m.id}>{(fn as (m: Model) => any)(m)}</td>
                    ))}
                  </tr>
                ))}
                <tr className="border-t border-gray-800">
                  <td className="py-2 font-medium">Evidence</td>
                  {comparedModels.map((m) => (
                    <td key={m.id}>
                      <EvidenceBadge evidence={evidenceFor(m.context_window, m.is_verified)} />
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
            <p className="text-xs text-gray-500 mt-3">
              Different models have different strengths; availability and context are declared by providers and verified where marked measured.
            </p>
          </div>
        )}
      </Card>
    </div>
  );
}