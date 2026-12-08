"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Card from "@/components/ui/Card";
import type { Model, Provider } from "@/lib/types";

export default function ModelsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [models, setModels] = useState<Model[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (!user) return;
    (async () => {
      try {
        setModels(await api.get<Model[]>("/models"));
      } catch {}
      try {
        setProviders(await api.get<Provider[]>("/providers"));
      } catch {}
    })();
  }, [user]);

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Models</h1>
      <Card>
        <h2 className="font-semibold mb-2">Registry</h2>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-400">
              <th className="py-2">ID</th>
              <th>Name</th>
              <th>Provider</th>
              <th>Enabled</th>
              <th>Context</th>
              <th>Tools</th>
            </tr>
          </thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.id} className="border-t border-gray-800">
                <td className="py-2">{m.id}</td>
                <td>{m.display_name || m.name}</td>
                <td>{providers.find((p) => p.id === m.provider_id)?.name ?? m.provider_id}</td>
                <td>{String(m.is_enabled)}</td>
                <td>{m.context_window ?? "-"}</td>
                <td>{String(m.supports_tools)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card>
        <h2 className="font-semibold mb-2">Benchmark rankings</h2>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-400">
              <th className="py-2">Rank</th>
              <th>Model</th>
              <th>Score</th>
              <th>Latency (ms)</th>
            </tr>
          </thead>
          <tbody>
            <tr className="border-t border-gray-800">
              <td colSpan={4} className="py-2 text-gray-500">No benchmark data yet.</td>
            </tr>
          </tbody>
        </table>
      </Card>
    </div>
  );
}