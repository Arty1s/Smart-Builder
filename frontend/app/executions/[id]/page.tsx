"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import type { Execution, ExecutionEvent } from "@/lib/types";
import EfficiencyReport from "@/components/efficiency/EfficiencyReport";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function ExecutionDetailPage() {
  const params = useParams();
  const id = Number(params?.id);
  const { user, loading } = useAuth();
  const router = useRouter();
  const [execution, setExecution] = useState<Execution | null>(null);
  const [events, setEvents] = useState<ExecutionEvent[]>([]);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try {
      const ex = await api.get<Execution>(`/executions/${id}`);
      setExecution(ex);
    } catch {
      // ignore
    }
    try {
      // events come via stream; also try fetching? no list endpoint; keep local
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    if (user && !Number.isNaN(id)) load();
  }, [user, id]);

  useEffect(() => {
    if (!user || Number.isNaN(id)) return;
    const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
    let cancelled = false;
    (async () => {
      const res = await fetch(`${API_BASE}/executions/${id}/events`, {
        credentials: "include",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.body) return;
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (!cancelled) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n\n");
        buffer = parts.pop() || "";
        for (const part of parts) {
          let eventName = "message";
          let dataStr = "";
          for (const line of part.split("\n")) {
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataStr += line.slice(5).trim();
          }
          if (!dataStr) continue;
          try {
            const data = JSON.parse(dataStr);
            if (eventName === "connected") continue;
            if (eventName === "done") {
              const ex = await api.get<Execution>(`/executions/${id}`);
              setExecution(ex);
              continue;
            }
            setEvents((prev) => [
              ...prev,
              {
                id: data.id ?? Date.now(),
                execution_id: id,
                event_type: eventName,
                payload: data.payload ?? null,
                sequence: data.sequence ?? prev.length + 1,
              },
            ]);
          } catch {
            // ignore
          }
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user, id]);

  const cancel = async () => {
    await api.post(`/executions/${id}/cancel`);
    const ex = await api.get<Execution>(`/executions/${id}`);
    setExecution(ex);
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Execution {id}</h1>
        <Button variant="danger" onClick={cancel}>Cancel</Button>
      </div>
      {execution && (
        <Card className="space-y-1 text-sm">
          <div>Status: {execution.status}</div>
          <div>Mode: {execution.mode}</div>
          <div>Profile: {execution.profile}</div>
          <div>Prompt: {execution.prompt}</div>
          <div>Total cost: {execution.total_cost ?? "-"}</div>
          {execution.error && <div className="text-red-400">Error: {execution.error}</div>}
          {execution.routing_explanation && <div>Routing: {execution.routing_explanation}</div>}
        </Card>
      )}
      {execution && (
        <EfficiencyReport executionId={id} routingExplanation={execution.routing_explanation} />
      )}
      <Card>
        <h2 className="font-semibold mb-2">Live events</h2>
        <div className="space-y-2 max-h-[60vh] overflow-auto">
          {events.length === 0 && <p className="text-gray-500 text-sm">No events yet.</p>}
          {events.map((ev) => (
            <div key={ev.id + "-" + ev.sequence} className="text-sm border-b border-gray-800 pb-2">
              <div className="text-gray-400">{ev.event_type} (seq {ev.sequence})</div>
              <pre className="whitespace-pre-wrap text-xs">{JSON.stringify(ev.payload, null, 2)}</pre>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
