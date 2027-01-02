"use client";

import { useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api, downloadArtifact } from "@/lib/api";
import { streamSSE } from "@/lib/sse";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import EmptyState from "@/components/ui/EmptyState";
import Input from "@/components/ui/Input";
import Link from "next/link";
import { ArrowLeft, PanelRight, RotateCcw } from "lucide-react";
import type { Execution, ExecutionEvent } from "@/lib/types";
import RoutingTransparency from "@/components/execution/RoutingTransparency";
import TaskChips from "@/components/execution/TaskChips";
import EfficiencyReport from "@/components/efficiency/EfficiencyReport";
import { executionModeDescription } from "@/lib/executionModes";
import ApprovalBanner from "@/components/execution/ApprovalBanner";
import FeedbackBar from "@/components/execution/FeedbackBar";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

function durationOf(events: ExecutionEvent[]): string {
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
    if (typeof p.duration_s === "number") return `${p.duration_s}s`;
    if (typeof p.duration === "number") return `${p.duration}s`;
  }
  if (events.length >= 2) {
    const first = events[0]?.created_at;
    const last = events[events.length - 1]?.created_at;
    if (first && last) {
      const d = (new Date(last).getTime() - new Date(first).getTime()) / 1000;
      if (Number.isFinite(d) && d >= 0) return `${d.toFixed(1)}s`;
    }
  }
  return "Not available";
}

function modelsOf(events: ExecutionEvent[]): string[] {
  const models = new Set<string>();
  for (const ev of events) {
    const p: any = ev.payload || {};
    if (ev.event_type === "ROUTE_DECISION") {
      if (p.model_id) models.add(String(p.model_id));
      if (Array.isArray(p.candidates)) {
        for (const c of p.candidates) if (c?.model_id) models.add(String(c.model_id));
      }
    }
    if (ev.event_type.startsWith("agent:") && p.model_id) models.add(String(p.model_id));
  }
  return Array.from(models);
}

function strategyOf(execution: Execution, events: ExecutionEvent[]): string {
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
    if (typeof p.strategy === "string") return p.strategy;
  }
  return (execution as any).strategy || "Not available";
}

function verificationOf(events: ExecutionEvent[]): string {
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
    const v = p.validation || p;
    const raw = String(v?.status ?? v?.verification_status ?? v?.quality ?? "").toUpperCase();
    if (raw.includes("PARTIAL")) return "PARTIALLY";
    if (raw.includes("UNVERIFIED")) return "UNVERIFIED";
    if (raw.includes("FAIL")) return "FAILED";
    if (raw.includes("VERIFIED") || raw === "VALID" || raw === "OK" || raw === "TRUE") return "VERIFIED";
  }
  return "UNVERIFIED";
}

function plainEvent(ev: ExecutionEvent): string {
  const t = (ev.event_type || "").toUpperCase();
  if (t.includes("ANALYZ")) return "Understood the request.";
  if (t.includes("ROUTE")) return "Selected a model.";
  if (t.includes("PLAN")) return "Planned the work.";
  if (t.includes("QUEUED")) return "Queued.";
  if (t.includes("RUNNING") || t.includes("START")) return "Worked on the task.";
  if (t.startsWith("AGENT:") || t.includes("AGENT")) return "Collaborated with a specialist.";
  if (t.includes("VALID") || t.includes("VERIF")) return "Verified the result.";
  if (t.includes("COMPLETE") || t.includes("DONE")) return "Completed.";
  if (t.includes("FAIL") || t.includes("ERROR")) return "Encountered an error.";
  const p: any = ev.payload || {};
  if (typeof p.output === "string") return p.output;
  if (typeof p.content === "string") return p.content;
  if (typeof p.result === "string") return p.result;
  return "Working…";
}

function eventLabel(ev: ExecutionEvent): string {
  const t = (ev.event_type || "").toLowerCase();
  const p: any = ev.payload || {};
  if (t.includes("plan_revision") || t.includes("plan revision")) {
    const parts: string[] = [];
    if (p.version != null) parts.push(`v${p.version}`);
    let line = "Plan revision";
    if (parts.length) line += " " + parts.join(" ");
    const trigger = p.trigger ?? p.reason ?? p.triggered_by ?? p.triggered;
    if (trigger) line += ` — ${trigger}`;
    const summary = p.summary ?? p.revision_summary ?? p.description ?? p.message;
    if (summary) line += `: ${summary}`;
    return line;
  }
  if (t.includes("approval")) {
    const summary = p.summary ?? p.message ?? p.reason ?? p.description;
    return summary ? `Approval: ${summary}` : "Approval requested.";
  }
  return plainEvent(ev);
}

function costActual(events: ExecutionEvent[], execution: Execution): string {
  if (typeof execution.total_cost === "number") return `$${execution.total_cost.toFixed(4)}`;
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
    if (typeof p.total_cost_usd === "number") return `$${p.total_cost_usd.toFixed(4)}`;
    if (typeof p.total_cost === "number") return `$${p.total_cost.toFixed(4)}`;
  }
  return "Not available";
}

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
  const [showDetails, setShowDetails] = useState(false);
  const [showRightPanel, setShowRightPanel] = useState(false);
  const [editPrompt, setEditPrompt] = useState("");
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try {
      const ex = await api.get<Execution>(`/executions/${id}`);
      setExecution(ex);
      setEditPrompt(ex.prompt || "");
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
                setEditPrompt(ex.prompt || "");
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
        strategy: strategyOf(execution, events),
      });
      router.push(`/executions/${exec.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Retry failed");
    }
  };

  const runEdited = async () => {
    if (!execution || !editPrompt.trim()) return;
    try {
      const exec = await api.post<Execution>("/executions", {
        prompt: editPrompt.trim(),
        mode: execution.mode,
        profile: execution.profile,
        project_id: execution.project_id,
        conversation_id: execution.conversation_id,
      });
      router.push(`/executions/${exec.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to run edited prompt");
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

  const models = modelsOf(events);
  const verification = verificationOf(events);

  return (
    <div className="flex min-w-0 gap-6">
      <div className="min-w-0 flex-1 space-y-6">
        <div>
          <Link href="/dashboard" className="mb-3 inline-flex items-center gap-1 text-[13px] text-[var(--muted)] hover:text-[var(--text)]">
            <ArrowLeft size={14} /> Usage
          </Link>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-center gap-3">
              <h1 className="text-[26px] font-semibold">Execution #{id}</h1>
              {execution ? <StatusPill status={execution.status} /> : null}
            </div>
            <div className="flex flex-wrap gap-2">
              {!isTerminal && (
                <Button variant="danger" onClick={cancel}>
                  Cancel
                </Button>
              )}
              <Button variant="secondary" onClick={retry}>
                <RotateCcw size={15} /> Retry
              </Button>
              <Button
                variant="ghost"
                className="hidden lg:inline-flex"
                onClick={() => setShowRightPanel((v) => !v)}
                aria-expanded={showRightPanel}
                aria-label={showRightPanel ? "Collapse details panel" : "Open details panel"}
              >
                <PanelRight size={15} /> {showRightPanel ? "Hide routing" : "Routing"}
              </Button>
            </div>
          </div>
          {execution?.prompt ? (
            <p className="mt-2 max-w-3xl text-[15px] text-[var(--text-secondary)]">{execution.prompt}</p>
          ) : null}
          {execution?.mode ? (
            <p className="mt-1 text-[13px] text-[var(--muted)]">
              <span className="font-medium text-[var(--text)]">Execution mode: </span>
              {executionModeDescription(execution.mode)}
            </p>
          ) : null}
          {Array.isArray(execution?.tasks) && execution!.tasks!.length > 0 ? (
            <div className="mt-3">
              <TaskChips tasks={execution!.tasks!} />
            </div>
          ) : null}
        </div>

        {error && (
          <div role="alert" className="space-y-1 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-500">
            <div>{error}</div>
            <div className="text-xs text-[var(--muted)]">
              Recovery: retry the execution, adjust the prompt, or verify model availability.
            </div>
          </div>
        )}

        {!execution && !error && <EmptyState title="No execution" />}

        {execution && (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <SummaryTile label="Models" value={models.length ? models.join(", ") : "Not available"} />
              <SummaryTile label="Strategy" value={strategyOf(execution, events)} />
              <SummaryTile label="Duration" value={durationOf(events)} />
              <SummaryTile label="Cost (actual)" value={costActual(events, execution)} />
            </div>
            <Card className="space-y-2 text-sm">
              <div className="flex items-center justify-between">
                <h2 className="text-[15px] font-semibold">Summary</h2>
                <span className="text-[12px] text-[var(--muted)]">Verification: <span className="font-medium text-[var(--text)]">{verification}</span></span>
              </div>
              {execution.routing_explanation && (
                <p className="leading-relaxed text-[var(--text-secondary)]">
                  <span className="font-medium text-[var(--text)]">Routing: </span>
                  {execution.routing_explanation}
                </p>
              )}
              {execution.error && <div className="text-red-500">Error: {execution.error}</div>}
            </Card>
          </>
        )}

        <ApprovalBanner
          executionId={id}
          status={execution?.status}
          events={events}
          onResolved={() => {
            load();
          }}
        />

        <FeedbackBar executionId={id} status={execution?.status} />

        {events.length > 0 && (
          <Card>
            <h2 className="mb-4 text-[15px] font-semibold">Progress</h2>
            <ol className="relative space-y-3 border-l border-[var(--border)] pl-5 text-sm">
              {collapseRuns(events.map((ev) => ({ key: ev.id + "-" + ev.sequence + "-p", text: eventLabel(ev) }))).map((row) => (
                <li key={row.key} className="relative">
                  <span className="absolute -left-[25px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-[var(--panel)] bg-[var(--accent)]" />
                  <span className="text-[var(--text-secondary)]">{row.text}</span>
                  {row.count > 1 ? <span className="ml-2 rounded-full bg-[var(--panel-2)] px-1.5 py-0.5 text-[11px] text-[var(--muted)]">×{row.count}</span> : null}
                </li>
              ))}
            </ol>
          </Card>
        )}

        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">Edit prompt and rerun</h2>
          </div>
          <Input value={editPrompt} onChange={(e) => setEditPrompt(e.target.value)} />
          <Button onClick={runEdited} disabled={!editPrompt.trim()}>
            Run edited prompt
          </Button>
        </Card>

        <Card>
          <button
            type="button"
            onClick={() => setShowDetails((v) => !v)}
            className="text-sm font-semibold text-[var(--accent)]"
          >
            {showDetails ? "Hide details" : "Show details"}
          </button>
          {showDetails && (
            <div className="mt-3 space-y-4">
              {execution && (
                <RoutingTransparency execution={execution} events={events} artifacts={artifacts} />
              )}
              <EfficiencyReport executionId={id} routingExplanation={execution?.routing_explanation} />
              <Card>
                <h2 className="font-semibold mb-2">Live events (technical)</h2>
                <div className="space-y-2 max-h-[60vh] overflow-auto">
                  {events.length === 0 && <p className="text-[var(--muted)] text-sm">No events yet.</p>}
                  {events.map((ev) => (
                    <div key={ev.id + "-" + ev.sequence} className="text-sm border-b border-[var(--border)] pb-2">
                      <div className="text-[var(--muted)]">{ev.event_type} (seq {ev.sequence})</div>
                      <pre className="whitespace-pre-wrap text-xs">{JSON.stringify(ev.payload, null, 2)}</pre>
                    </div>
                  ))}
                </div>
              </Card>
            </div>
          )}
        </Card>

        {artifacts.length > 0 && (
          <Card>
            <h2 className="font-semibold mb-2">Artifacts</h2>
            <div className="space-y-3">
              {artifacts.map((a) => (
                <div key={a.id} className="border border-[var(--border)] rounded p-3 space-y-2">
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
                    <pre className="whitespace-pre-wrap text-xs bg-[var(--bg)] p-2 rounded border border-[var(--border)] max-h-60 overflow-auto">
                      {artifactContent[a.id]}
                    </pre>
                  )}
                </div>
              ))}
            </div>
          </Card>
        )}

      </div>

      {showRightPanel && (
        <aside className="sticky top-0 hidden w-80 shrink-0 self-start lg:block">
          {execution && <RoutingTransparency execution={execution} events={events} />}
        </aside>
      )}
    </div>
  );
}

function collapseRuns(rows: Array<{ key: string; text: string }>): Array<{ key: string; text: string; count: number }> {
  const out: Array<{ key: string; text: string; count: number }> = [];
  for (const r of rows) {
    const last = out[out.length - 1];
    if (last && last.text === r.text) last.count += 1;
    else out.push({ ...r, count: 1 });
  }
  return out;
}

function SummaryTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="surface p-4">
      <div className="text-[12px] font-medium text-[var(--muted)]">{label}</div>
      <div className="mt-1 truncate text-[15px] font-semibold text-[var(--text)]" title={value}>{value}</div>
    </div>
  );
}

function StatusPill({ status }: { status: string }) {
  const s = String(status || "").toUpperCase();
  const cls =
    s === "COMPLETED"
      ? "bg-[var(--success-bg)] text-[var(--success)] border-[var(--success-line)]"
      : s === "FAILED"
      ? "bg-red-500/15 text-[var(--danger)] border-red-500/30"
      : "bg-[var(--accent-subtle)] text-[var(--accent-text)] border-[var(--accent-ring)]";
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[12px] font-semibold ${cls}`}>
      {s.charAt(0) + s.slice(1).toLowerCase()}
    </span>
  );
}
