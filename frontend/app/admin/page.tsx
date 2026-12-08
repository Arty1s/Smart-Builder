"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import type { Entitlement, Model, Provider } from "@/lib/types";

export default function AdminPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [providers, setProviders] = useState<Provider[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [health, setHealth] = useState<{ status: string; db: string } | null>(null);
  const [pname, setPname] = useState("");
  const [purl, setPurl] = useState("");
  const [pkey, setPkey] = useState("");
  const [tier, setTier] = useState("BASIC");

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try { setProviders(await api.get<Provider[]>("/providers")); } catch {}
    try { setModels(await api.get<Model[]>("/models")); } catch {}
    try { setEntitlement(await api.get<Entitlement>("/admin/entitlements")); } catch {}
    try { setHealth(await api.get<{ status: string; db: string }>("/admin/health")); } catch {}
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

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Admin</h1>

      <Card>
        <h2 className="font-semibold mb-2">Health</h2>
        <pre className="text-xs">{JSON.stringify(health, null, 2)}</pre>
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
        <div className="space-y-2">
          {providers.map((p) => (
            <div key={p.id} className="flex items-center justify-between border-b border-gray-800 py-2">
              <div className="text-sm">
                {p.name} ({p.kind}) enabled={String(p.is_enabled)} healthy={String(p.is_healthy)} mock={String(p.is_mock)}
              </div>
              <div className="flex gap-2">
                <Button variant="secondary" onClick={() => testProvider(p.id)}>Test</Button>
                <Button variant="danger" onClick={() => removeProvider(p.id)}>Delete</Button>
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <h2 className="font-semibold mb-2">Models (test)</h2>
        <div className="space-y-2">
          {models.map((m) => (
            <div key={m.id} className="flex items-center justify-between border-b border-gray-800 py-2">
              <div className="text-sm">{m.display_name || m.name}</div>
              <Button variant="secondary" onClick={() => testModel(m.id)}>Test</Button>
            </div>
          ))}
        </div>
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
        <h2 className="font-semibold mb-2">Routing policies</h2>
        <p className="text-sm text-gray-500">Routing policies managed server-side; no CRUD endpoint exposed in MVP.</p>
      </Card>
    </div>
  );
}