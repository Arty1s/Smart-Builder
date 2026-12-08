"use client";

import { useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api, downloadArtifact } from "@/lib/api";
import { streamSSE } from "@/lib/sse";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import type { Execution, ExecutionEvent } from "@/lib/types";
import RoutingTransparency from "@/components/execution/RoutingTransparency";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function ExecutionDetailPage() {
  const params = useParams();
  const id = Number(params?.id);
  const { user, loading } = useAuth();
  const router = useRouter();
  const [execution, setExecution] = useState<Execution | null>(null);
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [artifacts, setArtifacts] = useState<any[]>([]);
  const [artifactContent, setArtifactContent] = useState<Record<number, string>>({});
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try {
      const ex = await api.get<Execution>(`/executions/${id}`);
      setExecution(ex);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load execution");
    }
    try {
      const arts = await api.get<any[]>(`/artifacts/executions/${id}`);
      setArtifacts(arts);
    } catch {
      // artifacts endpoint may be unavailable; ignore
    }
  };

  useEffect(() => {
    if (user && !Number.isNaN(id)) load();
  }, [user, id]);

  useEffect(() => {
    if (!user || Number.isNaN(id)) return;
    const controller = new AbortController();
    abortRef.current = controller;
    const seen = new Set<string>();
    let cancelled = false;

    const run = async () => {
      let attempt = 0;
      while (!cancelled && attempt < 5 && !controller.signal.aborted) {
        try {
          for await (const msg of streamSSE(`/executions/${id}/events`, controller.signal)) {
            if (cancelled) break;
            if (msg.event === "connected") continue;
            if (msg.event === "done") {
              try {
                const ex = await api.get<Execution>(`/executions/${id}`);
                setExecution(ex);
              } catch {
                // ignore
              }
              try {
                const arts = await api.get<any[]>(`/artifacts/executions/${id}`);
                setArtifacts(arts);
              } catch {
                // ignore
              }
              cancelled = true;
              break;
            }
            const seq = msg.data?.sequence ?? msg.data?.id;
            const key = `${msg.event}:${seq ?? ""}`;
            if (seq != null && seen.has(key)) continue;
            if (seq != null) seen.add(key);
            setEvents((prev) => [
              ...prev,
              {
                id: msg.data?.id ?? Date.now(),
                execution_id: id,
                event_type: msg.event,
                payload: msg.data?.payload ?? msg.data ?? null,
                sequence: msg.data?.sequence ?? prev.length + 1,
                created_at: msg.data?.created_at ?? null,
              },
            ]);
          }
          if (cancelled) break;
          attempt++;
          await new Promise((r) => setTimeout(r, 1000));
        } catch (e) {
          if (controller.signal.aborted || cancelled) break;
          attempt++;
          setError(e instanceof Error ? e.message : "Streaming failed");
          await new Promise((r) => setTimeout(r, 1500));
        }
      }
    };
    run();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [user, id]);

  const cancel = async () => {
    try {
      await api.post(`/executions/${id}/cancel`);
      const ex = await api.get<Execution>(`/executions/${id}`);
      setExecution(ex);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Cancel failed");
    }
  };

  const retry = async () => {
    if (!execution) return;
    try {
      const exec = await api.post<Execution>("/executions", {
        prompt: execution.prompt,
        mode: execution.mode,
        profile: execution.profile,
        project_id: execution.project_id,
        conversation_id: execution.conversation_id,
      });
      router.push(`/executions/${exec.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Retry failed");
    }
  };

  const loadArtifactContent = async (aid: number) => {
    try {
      const data = await api.get<any>(`/artifacts/${aid}/content`);
      setArtifactContent((prev) => ({ ...prev, [aid]: data.content ?? "" }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load artifact");
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const isTerminal = execution
    ? ["COMPLETED", "FAILED", "CANCELLED"].includes(execution.status)
    : false;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Execution {id}</h1>
        <div className="flex gap-2">
          {!isTerminal && (
            <Button variant="danger" onClick={cancel}>
              Cancel
            </Button>
          )}
          <Button variant="secondary" onClick={retry}>
            Retry / Regenerate
          </Button>
        </div>
      </div>

      {error && (
        <div className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2">
          {error}
        </div>
      )}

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

      {execution && <RoutingTransparency execution={execution} events={events} />}

      {artifacts.length > 0 && (
        <Card>
          <h2 className="font-semibold mb-2">Artifacts</h2>
          <div className="space-y-3">
            {artifacts.map((a) => (
              <div key={a.id} className="border border-gray-800 rounded p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="text-sm font-medium">{a.name}</div>
                  <div className="flex gap-2">
                    <Button variant="secondary" onClick={() => loadArtifactContent(a.id)}>
                      Preview
                    </Button>
                    <Button variant="secondary" onClick={() => downloadArtifact(a.id, a.name)}>
                      Download
                    </Button>
                  </div>
                </div>
                {artifactContent[a.id] !== undefined && (
                  <pre className="whitespace-pre-wrap text-xs bg-gray-950/50 p-2 rounded border border-gray-800 max-h-60 overflow-auto">
                    {artifactContent[a.id]}
                  </pre>
                )}
              </div>
            ))}
          </div>
        </Card>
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
